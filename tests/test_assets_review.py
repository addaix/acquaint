"""Findings of the independent review of the asset manifest (#41), as tests."""

import hashlib

import pytest

from acquaint import tools
from acquaint.assets import add_asset, assets_dir, get_asset, release_blobs
from acquaint.lint import lint_store
from acquaint.store import AcquaintError, Store

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
OTHER = b"other bytes"
H = hashlib.sha256(PNG).hexdigest()


def _disk(tmp_path):
    data, assets = tmp_path / "data", tmp_path / "assets"
    store = Store(data)
    for slug in ("ada", "mal"):
        store[f"people/{slug}"] = {"PROFILE.md": f"---\nid: {slug}\nname: {slug.title()}\n---\n"}
    src = tmp_path / "me.png"
    src.write_bytes(PNG)
    return data, assets, store, src


def _add(who, data, assets, src, asset_id="headshot"):
    return tools.asset_add(who, asset_id, str(src), kind="photo", label="clear", source="operator", data_dir=str(data), assets_dir=str(assets))


@pytest.mark.parametrize("alias", ["./{h}", "//{h}", "{H}", "sub/{h}"])
def test_a_non_hash_blob_key_is_neither_read_nor_deleted(tmp_path, alias):
    data, assets, store, src = _disk(tmp_path)
    _add("person:ada", data, assets, src)
    store.files["people/mal/assets/manifest.yaml"] = (
        "assets:\n  - {id: x, kind: photo, label: clear, source: operator, recorded: 2026-11-09, blob: '"
        + alias.format(h=H, H=H.upper())
        + "'}\n"
    )
    with pytest.raises(AcquaintError):
        tools.asset_get("person:mal", "x", data_dir=str(data), assets_dir=str(assets))
    tools.forget("people/mal", confirm=True, data_dir=str(data), assets_dir=str(assets))
    assert (assets / H).exists()


def test_forget_keeps_a_shared_blob_while_any_manifest_does_not_parse(tmp_path):
    data, assets, store, src = _disk(tmp_path)
    _add("person:ada", data, assets, src)
    _add("person:mal", data, assets, src)
    store.files["people/ada/assets/manifest.yaml"] = "assets: [unclosed\n"
    out = tools.forget("people/mal", confirm=True, data_dir=str(data), assets_dir=str(assets))
    assert (assets / H).exists() and out["warnings"]


def test_variant_blobs_count_as_named_and_are_released_with_their_record(tmp_path):
    data, assets, store, src = _disk(tmp_path)
    _add("person:ada", data, assets, src)
    (assets / hashlib.sha256(OTHER).hexdigest()).write_bytes(OTHER)
    d2 = hashlib.sha256(OTHER).hexdigest()
    store.files["people/ada/assets/manifest.yaml"] = (
        f"assets:\n  - {{id: headshot, kind: photo, label: clear, source: operator, recorded: 2026-11-09, blob: {H}, variants: {{dark: {{blob: {d2}}}}}}}\n"
    )
    tools.forget("people/ada", confirm=True, data_dir=str(data), assets_dir=str(assets))
    assert not (assets / H).exists() and not (assets / d2).exists()


def test_a_malformed_variant_is_an_acquaint_error_and_a_lint_error(tmp_path):
    data, assets, store, src = _disk(tmp_path)
    _add("person:ada", data, assets, src)
    store.files["people/ada/assets/manifest.yaml"] = (
        f"assets:\n  - {{id: headshot, kind: photo, label: clear, source: operator, recorded: 2026-11-09, blob: {H}, variants: {{dark: x}}}}\n"
    )
    with pytest.raises(AcquaintError):
        tools.asset_get("person:ada", "headshot", variant="dark", data_dir=str(data), assets_dir=str(assets))
    assert any(f["rule"] == "assets-shape" for f in lint_store(store, "people/ada")["errors"])


def test_the_inside_check_sees_through_symlinks_and_the_reverse(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    link = tmp_path / "link"
    link.symlink_to(data)
    for bad in (link, link / "sub", data, data / "x", tmp_path):
        with pytest.raises(AcquaintError):
            assets_dir(bad, data_root=data)
    with pytest.raises(AcquaintError, match="absolute"):
        assets_dir("relative/dir", data_root=data, from_config=True)


def test_asset_ls_does_not_hand_red_details_to_an_mcp_client(tmp_path):
    data, assets, store, src = _disk(tmp_path)
    tools.asset_add("person:ada", "scan", str(src), kind="document", label="red", source="operator", alt="her passport scan", data_dir=str(data), assets_dir=str(assets))
    rows = tools.asset_ls("person:ada", data_dir=str(data))["assets"]
    assert rows[0]["id"] == "scan" and "alt" not in rows[0] and "passport" not in str(tools.asset_ls("person:ada", data_dir=str(data)))
    assert "name" not in store["people/ada"].text("assets/manifest.yaml")  # the file name is not recorded


def test_forget_with_an_unusable_blob_store_leaves_the_record(tmp_path):
    data, assets, store, src = _disk(tmp_path)
    _add("person:ada", data, assets, src)
    with pytest.raises(AcquaintError):
        tools.forget("people/ada", confirm=True, data_dir=str(data), assets_dir=str(data / "inside"))
    assert "people/ada" in Store(data)


def test_lint_flags_binaries_the_suffix_list_misses(tmp_path):
    data, assets, store, src = _disk(tmp_path)
    store.files["people/ada/copy.tif"] = "x"
    store.files["people/ada/blob"] = "\x00\x01binary"
    errors = [f["file"] for f in lint_store(store, "people/ada")["errors"] if f["rule"] == "assets-binary-committed"]
    assert any(e.endswith("copy.tif") for e in errors) and any(e.endswith("/blob") or e == "blob" for e in errors)


def test_asset_get_refuses_to_write_into_the_data_root_or_over_a_file(tmp_path):
    data, assets, store, src = _disk(tmp_path)
    _add("person:ada", data, assets, src)
    kw = dict(data_dir=str(data), assets_dir=str(assets))
    with pytest.raises(AcquaintError):
        tools.asset_get("person:ada", "headshot", out=str(data / "people/ada/copy.png"), **kw)
    existing = tmp_path / "keep.png"
    existing.write_bytes(b"mine")
    with pytest.raises(AcquaintError):
        tools.asset_get("person:ada", "headshot", out=str(existing), **kw)
    assert existing.read_bytes() == b"mine"
    with pytest.raises(AcquaintError):
        tools.asset_get("person:ada", "headshot", out=str(tmp_path / "nodir" / "x.png"), **kw)
    assert tools.asset_get("person:ada", "headshot", out=str(existing), force=True, **kw)["ok"]


def test_the_surface_classes_keep_add_and_get_off_mcp():
    from acquaint.mcp import refs

    exposed = [r.split(":", 1)[1] for r in refs()]
    assert "asset_add" not in exposed and "asset_get" not in exposed
