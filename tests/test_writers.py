"""Several writers of one record at once: nobody's line is lost, and a write that fails leaves the file as it was."""

import os
import stat
import sys
import threading
import time

import pytest

from acquaint import digests as digests_module
from acquaint.digests import append_batch, find_digest, mark_digest, new_digest, sweep_digests
from acquaint.edit import append_observation, forget_entity, new_entity, rename_entity
from acquaint.locks import LockTimeout, ledger_lock, write_whole
from acquaint.records import load_yaml
from acquaint.store import AcquaintError, Store

TODAY = "2026-09-11"
KEY = "people/ada-lovelace"
REF = "whatsapp:ada-lovelace"
CHECKED = "2026-09-10T08:00:00+00:00"
AT = "[at: 2026-09-10T08:00:00+00:00]"


@pytest.fixture
def ada(store):
    new_entity(store, "person", "Ada Lovelace", today=TODAY)
    return store


def _at_once(*jobs):
    """Run the jobs from one start line; whatever one raises is raised here."""
    start, failed = threading.Barrier(len(jobs)), []

    def run(job):
        start.wait()
        try:
            job()
        except Exception as error:  # noqa: BLE001
            failed.append(error)

    threads = [threading.Thread(target=run, args=(job,)) for job in jobs]
    [t.start() for t in threads]
    [t.join() for t in threads]
    if failed:
        raise failed[0]


def _slow_reader(monkeypatch):
    """Long enough between reading a digest and writing it back for another writer to come."""
    real = digests_module._load

    def load(*args):
        found = real(*args)
        time.sleep(0.02)
        return found

    monkeypatch.setattr(digests_module, "_load", load)


def test_batches_written_at_once_are_all_kept(ada, monkeypatch):
    new_digest(ada[KEY], REF, today=TODAY)
    _slow_reader(monkeypatch)
    batch = lambda n: append_batch(ada[KEY], REF, heading=f"Week {n}", rows={"Themes": [f"Loom {n} {AT}"]}, today=TODAY)  # noqa: E731
    _at_once(*(lambda n=n: batch(n) for n in range(6)))
    text = ada[KEY][find_digest(ada[KEY], REF)["file"]]
    assert [n for n in range(6) if f"### Week {n}\n" not in text] == []


def test_a_sweep_and_a_watermark_written_at_once_are_both_kept(ada, monkeypatch):
    new_digest(ada[KEY], REF, today=TODAY)
    _slow_reader(monkeypatch)
    _at_once(
        lambda: mark_digest(ada[KEY], REF, CHECKED, today=TODAY),
        lambda: mark_digest(ada[KEY], REF, CHECKED, scope="style", today=TODAY),
        lambda: sweep_digests(ada[KEY], "whatsapp", CHECKED, today=TODAY),
    )
    found = find_digest(ada[KEY], REF)
    assert found["through"] == {"content": CHECKED, "style": CHECKED} and found["checked"] == CHECKED


def test_a_new_digest_does_not_replace_one_made_meanwhile(ada):
    made = []
    _at_once(*(lambda: made.append(_made(ada)) for _ in range(6)))
    assert sorted(made) == [False] * 5 + [True]


def _made(store):
    try:
        return bool(new_digest(store[KEY], REF, today=TODAY))
    except Exception as error:  # noqa: BLE001
        assert "already has a digest" in str(error)
        return False


def test_a_digest_somebody_is_writing_is_waited_for(ada, monkeypatch):
    new_digest(ada[KEY], REF, today=TODAY)
    monkeypatch.setattr(digests_module, "ledger_lock", lambda entity, file: ledger_lock(entity, file, timeout=0.05))
    with ledger_lock(ada[KEY], "digests"):
        with pytest.raises(LockTimeout, match="digests is being written by someone else"):
            mark_digest(ada[KEY], REF, CHECKED, today=TODAY)
    assert mark_digest(ada[KEY], REF, CHECKED, today=TODAY)["through"] == {"content": CHECKED}


def test_a_handle_recorded_during_a_rename_is_kept(ada, monkeypatch):
    """Both change identities.yaml: the rename waits, and works from what the other wrote."""
    new_entity(ada, "project", "Heron", today=TODAY)
    path = f"{KEY}/identities.yaml"
    ada.files[path] = "identities:\n- platform: github\n  value: ada-loom\n  source: project:heron\n"
    real, once = Store.append_text, []

    def slow(self, *args):  # the log entry, written under the lock after the handle
        if not once:
            once.append(1)
            started.set()
            time.sleep(0.2)
        return real(self, *args)

    started = threading.Event()
    monkeypatch.setattr(Store, "append_text", slow)
    record = threading.Thread(target=lambda: append_observation(ada, "ada-lovelace", "email:ada@example.org", kind="identity", source="a page", today=TODAY))
    record.start()
    started.wait(5)
    began = time.monotonic()
    rename_entity(ada, "project:heron", "osprey", today=TODAY)
    waited = time.monotonic() - began
    record.join()
    rows = load_yaml(ada.files[path])[0]["identities"]
    assert [row["value"] for row in rows] == ["ada-loom", "ada@example.org"] and rows[0]["source"] == "project:osprey"
    assert waited > 0.1, "it did not write while the other was at it"


# ------------------------------------------------------------- whole, or not at all


@pytest.fixture
def on_disk(tmp_path):
    store = Store(tmp_path / "data")
    new_entity(store, "person", "Ada Lovelace", today=TODAY)
    new_digest(store[KEY], REF, today=TODAY)
    append_observation(store, "ada-lovelace", "github:ada-loom", kind="identity", source="a page", today=TODAY)
    return store


@pytest.mark.parametrize(
    "write",
    [
        lambda s: mark_digest(s[KEY], REF, CHECKED, today=TODAY),
        lambda s: append_batch(s[KEY], REF, heading="Week 1", rows={"Themes": [f"Loom {AT}"]}, today=TODAY),
        lambda s: new_digest(s[KEY], "slack:ada", today=TODAY),
        lambda s: append_observation(s, "ada-lovelace", "email:ada@example.org", kind="identity", source="a page", today=TODAY),
    ],
    ids=["watermark", "batch", "new digest", "handle"],
)
def test_a_write_that_fails_leaves_everything_as_it_was(on_disk, monkeypatch, write):
    def fails(*args):
        raise OSError("no space left")

    texts = lambda: {str(p): p.read_bytes() for p in on_disk.root.rglob("*") if p.is_file() and p.suffix != ".lock"}  # noqa: E731
    before = texts()
    monkeypatch.setattr("acquaint.locks.os.replace", fails)
    with pytest.raises(OSError, match="no space left"):
        write(on_disk)
    assert texts() == before


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes and links")
def test_a_whole_write_keeps_who_may_read_the_file_and_goes_through_a_link(on_disk, tmp_path):
    path = on_disk.root / KEY / "identities.yaml"
    os.chmod(path, 0o600)
    write_whole(on_disk[KEY], "identities.yaml", "identities: []\n")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    elsewhere = tmp_path / "kept.yaml"
    elsewhere.write_text("old")
    path.unlink()
    path.symlink_to(elsewhere)
    write_whole(on_disk[KEY], "identities.yaml", "identities: []\n")
    assert path.is_symlink() and elsewhere.read_text() == "identities: []\n"


@pytest.mark.parametrize("file", ["asks.yaml", "digests/x.md"])
def test_a_record_that_is_gone_does_not_come_back_with_one_file(on_disk, file):
    entity = on_disk[KEY]
    forget_entity(on_disk, "person:ada-lovelace", confirm=True, today=TODAY)
    with pytest.raises(AcquaintError, match="not there any more"):
        write_whole(entity, file, "x: 1\n")
    assert not (on_disk.root / KEY).exists()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes and links")
def test_a_file_that_is_a_link_to_nowhere_is_said_to_be_one(on_disk, tmp_path):
    path = on_disk.root / KEY / "identities.yaml"
    path.unlink()
    path.symlink_to(tmp_path / "nowhere" / "identities.yaml")
    with pytest.raises(AcquaintError, match="a link to a place that is not there"):
        write_whole(on_disk[KEY], "identities.yaml", "identities: []\n")


def test_a_new_file_is_as_private_as_a_plain_one(on_disk):
    write_whole(on_disk[KEY], "new.yaml", "a: 1\n")
    new, plain = (on_disk.root / KEY / name for name in ("new.yaml", "plain.yaml"))
    plain.write_text("a: 1\n")
    assert stat.S_IMODE(new.stat().st_mode) == stat.S_IMODE(plain.stat().st_mode)


@pytest.mark.skipif(sys.platform == "win32", reason="no such modes there")
def test_the_copy_being_written_is_nobody_elses_to_read(on_disk, monkeypatch):
    path = on_disk.root / KEY / "identities.yaml"
    path.chmod(0o600)
    seen = []
    monkeypatch.setattr("acquaint.locks.shutil.copymode", lambda _, temporary: seen.append(stat.S_IMODE(os.stat(temporary).st_mode)))
    write_whole(on_disk[KEY], "identities.yaml", "identities: []\n")
    assert seen == [0o600]


def test_a_rename_and_a_new_digest_take_the_lock_of_the_digests(ada, monkeypatch):
    new_entity(ada, "project", "Heron", today=TODAY)
    ada.files[f"{KEY}/digests/x.md"] = "- About project:heron [source: operator]\n"
    monkeypatch.setattr("acquaint.edit.RELINK_LOCK_TIMEOUT", 0.05)
    monkeypatch.setattr(digests_module, "ledger_lock", lambda entity, file: ledger_lock(entity, file, timeout=0.05))
    with ledger_lock(ada[KEY], "digests"):
        with pytest.raises(LockTimeout):
            new_digest(ada[KEY], REF, today=TODAY)
        result = rename_entity(ada, "project:heron", "osprey", today=TODAY)
    assert result["not_relinked"] == [f"{KEY}/digests/x.md"]
