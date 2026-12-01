"""asset gc: sweep the blobs no manifest names (#93)."""

import hashlib
import threading

import pytest

from acquaint import tools
from acquaint.assets import blob_lock, gc_assets
from acquaint.store import AcquaintError, Store

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
ORPHAN = b"orphan bytes"
H, HO = hashlib.sha256(PNG).hexdigest(), hashlib.sha256(ORPHAN).hexdigest()


def _world(tmp_path):
    data, assets = tmp_path / "data", tmp_path / "assets"
    store = Store(data)
    store["people/ada"] = {"PROFILE.md": "---\nid: ada\nname: Ada\n---\n"}
    src = tmp_path / "me.png"
    src.write_bytes(PNG)
    tools.asset_add("person:ada", "headshot", str(src), kind="photo", label="clear", source="operator", data_dir=str(data), assets_dir=str(assets))
    (assets / HO).write_bytes(ORPHAN)
    (assets / "notes.txt").write_text("not a blob key")
    return data, assets, store


def test_dry_run_reports_and_deletes_nothing(tmp_path):
    data, assets, _ = _world(tmp_path)
    out = tools.asset_gc(dry_run=True, data_dir=str(data), assets_dir=str(assets))
    assert out["unreferenced"] == [HO] and out["deleted"] == [] and (assets / HO).exists()


def test_gc_deletes_only_unreferenced_hash_keyed_blobs(tmp_path):
    data, assets, _ = _world(tmp_path)
    out = tools.asset_gc(data_dir=str(data), assets_dir=str(assets))
    assert out["deleted"] == [HO] and not (assets / HO).exists()
    assert (assets / H).exists() and (assets / "notes.txt").exists()  # used, and not ours


def test_gc_aborts_while_a_manifest_cannot_be_read(tmp_path):
    data, assets, store = _world(tmp_path)
    store.files["people/ada/assets/manifest.yaml"] = "assets: [unclosed\n"
    with pytest.raises(AcquaintError, match="cannot be read"):
        tools.asset_gc(data_dir=str(data), assets_dir=str(assets))
    assert (assets / HO).exists() and (assets / H).exists()


def test_gc_works_on_any_mapping(tmp_path):
    _, _, store = _world(tmp_path)
    blobs = {H: PNG, HO: ORPHAN, "keep-me": b"x"}
    out = gc_assets(store, blobs)
    assert out["deleted"] == [HO] and set(blobs) == {H, "keep-me"}


def test_the_lock_excludes_a_second_holder(tmp_path):
    held, order = threading.Event(), []

    def first():
        with blob_lock(tmp_path):
            held.set()
            order.append("first in")
            threading.Event().wait(0.3)
            order.append("first out")

    t = threading.Thread(target=first)
    t.start()
    held.wait()
    with blob_lock(tmp_path):
        order.append("second in")
    t.join()
    assert order == ["first in", "first out", "second in"]
