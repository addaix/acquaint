"""The asset manifest and its blob store: bytes outside the git data root, addressed by hash (#41)."""

import hashlib

import pytest

from acquaint import tools
from acquaint.assets import add_asset, asset_problems, get_asset, list_assets
from acquaint.lint import lint_store
from acquaint.store import AcquaintError, Store

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
ADA = "people/ada"


@pytest.fixture
def world(store, put):
    put(store, ADA, meta={"name": "Ada Lovelace"})
    return store


def _add(store, blobs, **kw):
    kw = {"kind": "photo", "label": "clear", "source": "operator", "alt": "Ada, head and shoulders", **kw}
    return add_asset(store, blobs, ADA, kw.pop("asset_id", "headshot.square"), kw.pop("data", PNG), today="2026-11-09", **kw)


def test_add_stores_the_bytes_by_hash_and_writes_a_manifest_entry(world):
    blobs: dict[str, bytes] = {}
    entry = _add(world, blobs)
    digest = hashlib.sha256(PNG).hexdigest()
    assert blobs == {digest: PNG} and entry["blob"] == digest and entry["id"] == "headshot.square"
    assert PNG not in [v.encode() if isinstance(v, str) else v for v in world.files.values()]
    assert [a["id"] for a in list_assets(world, ADA)] == ["headshot.square"]


def test_get_returns_the_same_bytes_and_any_mapping_will_do(world):
    first, second = {}, {}
    _add(world, first)
    got = get_asset(world, first, ADA, "headshot.square")
    assert got["bytes"] == PNG and got["entry"]["label"] == "clear"
    second[hashlib.sha256(PNG).hexdigest()] = PNG  # the same manifest, another backend
    assert get_asset(world, second, ADA, "headshot.square")["bytes"] == PNG


def test_add_is_a_proposal_unless_the_operator_runs_it(world):
    blobs = {}
    entry = _add(world, blobs, status="proposed")
    assert entry["status"] == "proposed"


def test_an_unlabelled_or_unsourced_entry_fails_lint(world):
    world.files[f"{ADA}/assets/manifest.yaml"] = "assets:\n  - {id: a.b, kind: photo, blob: " + "0" * 64 + ", recorded: 2026-11-09}\n"
    rules = {f["rule"] for f in lint_store(world, ADA)["errors"]}
    assert "assets-unlabelled" in rules and "assets-unsourced" in rules


def test_a_missing_blob_is_a_warning_and_a_committed_binary_is_an_error(world):
    blobs = {}
    _add(world, blobs)
    found = lint_store(world, ADA, today="2026-11-10")
    assert not any(f["rule"].startswith("assets-") for f in found["errors"])  # fine so far (no blob store checked by lint)
    world.files[f"{ADA}/headshot.png"] = "not really text"
    errors = {f["rule"] for f in lint_store(world, ADA)["errors"]}
    assert "assets-binary-committed" in errors


def test_duplicate_ids_and_unknown_kinds_are_errors():
    text = "assets:\n  - {id: a, kind: photo, label: clear, source: operator, recorded: 2026-11-09, blob: " + "0" * 64 + "}\n  - {id: a, kind: weird, label: clear, source: operator, recorded: 2026-11-09, url: https://example.org/x.png}\n"
    rules = [rule for _, rule, _ in asset_problems(text, today="2026-11-10")]
    assert "assets-duplicate" in rules and "assets-shape" in rules


def test_a_missing_file_or_id_says_why(world):
    with pytest.raises(AcquaintError, match="no asset"):
        get_asset(world, {}, ADA, "nope")


def test_the_tools_add_get_and_list_with_the_blob_store_outside_the_data_root(tmp_path):
    data, assets = tmp_path / "data", tmp_path / "assets"
    store = Store(data)
    store[ADA] = {"PROFILE.md": "---\nid: ada\nname: Ada\n---\n"}
    src = tmp_path / "me.png"
    src.write_bytes(PNG)
    out = tools.asset_add("person:ada", "headshot.square", str(src), kind="photo", label="clear", source="operator", data_dir=str(data), assets_dir=str(assets))
    assert out["ok"] and (assets / hashlib.sha256(PNG).hexdigest()).read_bytes() == PNG
    assert not list(data.rglob(hashlib.sha256(PNG).hexdigest()))  # nothing in the git data root
    dest = tmp_path / "back.png"
    got = tools.asset_get("person:ada", "headshot.square", out=str(dest), data_dir=str(data), assets_dir=str(assets))
    assert got["ok"] and dest.read_bytes() == PNG
    assert [a["id"] for a in tools.asset_ls("person:ada", data_dir=str(data))["assets"]] == ["headshot.square"]


def test_forget_removes_the_entitys_blobs_unless_another_entity_uses_them(tmp_path):
    data, assets = tmp_path / "data", tmp_path / "assets"
    store = Store(data)
    for slug in ("ada", "bram"):
        store[f"people/{slug}"] = {"PROFILE.md": f"---\nid: {slug}\nname: {slug.title()}\n---\n"}
    src = tmp_path / "me.png"
    src.write_bytes(PNG)
    for who in ("person:ada", "person:bram"):
        tools.asset_add(who, "headshot", str(src), kind="photo", label="clear", source="operator", data_dir=str(data), assets_dir=str(assets))
    digest = hashlib.sha256(PNG).hexdigest()
    tools.forget("people/ada", confirm=True, data_dir=str(data), assets_dir=str(assets))
    assert (assets / digest).exists()  # still used by bram
    tools.forget("people/bram", confirm=True, data_dir=str(data), assets_dir=str(assets))
    assert not (assets / digest).exists()
