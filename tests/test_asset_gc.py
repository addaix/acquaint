"""asset gc: sweep the blobs no manifest names (#93)."""

import hashlib
import sys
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
    out = tools.asset_gc(dry_run=True, older_than_days=0, data_dir=str(data), assets_dir=str(assets))
    assert out["unreferenced"] == [HO] and out["deleted"] == [] and (assets / HO).exists()


def test_gc_deletes_only_unreferenced_hash_keyed_blobs(tmp_path):
    data, assets, _ = _world(tmp_path)
    out = tools.asset_gc(older_than_days=0, data_dir=str(data), assets_dir=str(assets))
    assert out["deleted"] == [HO] and not (assets / HO).exists()
    assert (assets / H).exists() and (assets / "notes.txt").exists()  # used, and not ours


def test_gc_aborts_while_a_manifest_cannot_be_read(tmp_path):
    data, assets, store = _world(tmp_path)
    store.files["people/ada/assets/manifest.yaml"] = "assets: [unclosed\n"
    with pytest.raises(AcquaintError, match="cannot be read"):
        tools.asset_gc(older_than_days=0, data_dir=str(data), assets_dir=str(assets))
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


# ---- findings of the independent review


def _gc(data, assets, **kw):
    return tools.asset_gc(data_dir=str(data), assets_dir=str(assets), older_than_days=0, **kw)


def test_gc_spares_a_blob_younger_than_the_grace_period(tmp_path):
    data, assets, _ = _world(tmp_path)
    out = tools.asset_gc(data_dir=str(data), assets_dir=str(assets))  # default grace: fresh blobs stay
    assert out["deleted"] == [] and (assets / HO).exists()
    import os, time

    old = time.time() - 30 * 86400
    os.utime(assets / HO, (old, old))
    assert tools.asset_gc(data_dir=str(data), assets_dir=str(assets))["deleted"] == [HO]


def test_a_mapping_without_mtimes_needs_the_grace_period_off(tmp_path):
    _, _, store = _world(tmp_path)
    with pytest.raises(AcquaintError, match="age"):
        gc_assets(store, {H: PNG, HO: ORPHAN}, min_age=86400)


@pytest.mark.parametrize("how", ["capitalised-folder", "no-profile", "manifest.yml", "uppercase", "prefixed", "variants-list", "string-entry", "duplicate-key"])
def test_gc_keeps_bytes_a_damaged_or_unaddressable_record_still_names(tmp_path, how):
    data, assets, store = _world(tmp_path)
    key = "people/ada"
    manifest = f"{key}/assets/manifest.yaml"
    text = store.files[manifest]
    if how == "capitalised-folder":  # a folder the store cannot address (a name with a space)
        store.files["people/Ada Lovelace/assets/manifest.yaml"] = text
        del store.files[manifest]
    elif how == "no-profile":
        del store.files[f"{key}/PROFILE.md"]
    elif how == "manifest.yml":
        store.files[f"{key}/assets/manifest.yml"] = text
        del store.files[manifest]
    elif how == "uppercase":
        store.files[manifest] = text.replace(H, H.upper())
    elif how == "prefixed":
        store.files[manifest] = text.replace(H, "sha256:" + H)
    elif how == "variants-list":
        store.files[manifest] = text.replace("blob:", "variants: [x]\n    blob:")
    elif how == "string-entry":
        store.files[manifest] = f"assets:\n  - {H}\n"
    else:
        store.files[manifest] = text.replace(f"blob: {H}", f"blob: {H}\n    blob: {H}")
    try:
        _gc(data, assets)
    except AcquaintError:
        pass  # a refusal also keeps the bytes
    assert (assets / H).exists()


def test_gc_keeps_a_variant_blob(tmp_path):
    data, assets, store = _world(tmp_path)
    store.files["people/ada/assets/manifest.yaml"] = (
        f"assets:\n  - {{id: a, kind: photo, label: clear, source: operator, recorded: 2026-11-09, blob: {H}, variants: {{small: {{blob: {HO}}}}}}}\n"
    )
    assert _gc(data, assets)["deleted"] == [] and (assets / HO).exists()


@pytest.mark.skipif(sys.platform == "win32", reason="the cross-process lock is an flock: on Windows only the process lock is held")
def test_the_timeout_holds_when_another_process_has_the_lock(tmp_path):
    import subprocess, sys, time

    code = (
        "import sys, time\n"
        "from acquaint.assets import blob_lock\n"
        "with blob_lock(sys.argv[1]):\n"
        "    print('held', flush=True); time.sleep(4)\n"
    )
    child = subprocess.Popen([sys.executable, "-c", code, str(tmp_path)], stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == "held"
        start = time.time()
        with pytest.raises(AcquaintError, match="busy"):
            with blob_lock(tmp_path, timeout=0.5):
                pass
        assert time.time() - start < 3
    finally:
        child.wait()


def test_add_gc_and_release_hold_the_lock(tmp_path, monkeypatch):
    from acquaint import assets as assets_module

    held = []

    def probe(real):
        def wrapper(*a, **k):
            held.append(any(lock.locked() for lock in assets_module._process_locks.values()))
            return real(*a, **k)

        return wrapper

    monkeypatch.setattr(tools, "add_asset", probe(tools.add_asset))
    monkeypatch.setattr(tools, "gc_assets", probe(tools.gc_assets))
    monkeypatch.setattr(tools, "release_blobs", probe(tools.release_blobs))
    data, assets, _ = _world(tmp_path)
    _gc(data, assets)
    tools.forget("people/ada", confirm=True, data_dir=str(data), assets_dir=str(assets))
    assert held and all(held)
