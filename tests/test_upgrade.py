"""Upgrade fixtures use synthetic data only, with the old database still in WAL mode."""

from contextlib import closing
import sqlite3
import pytest

from sky_tower_orchestrator.upgrade import migrate_home, migrate_project


def test_import_preserves_wal_boards_settings_and_credentials(tmp_path):
    old = tmp_path / ".pathly"
    old.mkdir()
    (old / "server_secret.txt").write_text("fixture-secret")
    (old / "global").mkdir()
    (old / "global" / "BOARD.json").write_text("{}")
    new = tmp_path / ".sky-tower"
    with closing(sqlite3.connect(old / "pathly.db")) as live:
        live.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE app_settings(key TEXT, value TEXT);
            CREATE TABLE comms_messages(text TEXT, artifact_path TEXT);
            CREATE TABLE comms_artifacts(path TEXT);
            INSERT INTO app_settings VALUES('theme','dark');
            INSERT INTO comms_messages VALUES('Pathly history','pathly/features/one/spec.md');
            INSERT INTO comms_artifacts VALUES('C:\\work\\pathly\\project\\doc.md');
            """)
        migrate_home(tmp_path)
        assert (
            live.execute("SELECT artifact_path FROM comms_messages")
            .fetchone()[0]
            .startswith("pathly/")
        )
    assert (new / "server_secret.txt").read_text() == "fixture-secret"
    assert (new / "global" / "BOARD.json").read_text() == "{}"
    with closing(sqlite3.connect(new / "tower.db")) as db:
        assert db.execute("SELECT * FROM app_settings").fetchone() == ("theme", "dark")
        assert db.execute("SELECT * FROM comms_messages").fetchone() == (
            "Pathly history",
            "tower/features/one/spec.md",
        )
        assert db.execute("SELECT path FROM comms_artifacts").fetchone() == (
            r"C:\work\tower\project\doc.md",
        )
    (new / "server_secret.txt").write_text("rotated")
    migrate_home(tmp_path)
    assert (new / "server_secret.txt").read_text() == "rotated"


def test_invalid_database_does_not_publish_partial_import(tmp_path):
    old = tmp_path / ".pathly"
    old.mkdir()
    (old / "pathly.db").write_bytes(b"corrupt")
    with pytest.raises(sqlite3.DatabaseError):
        migrate_home(tmp_path)
    assert not (tmp_path / ".sky-tower" / "tower.db").exists()
    assert (old / "pathly.db").read_bytes() == b"corrupt"


def test_project_merge_only_fills_gaps(tmp_path):
    old = tmp_path / "pathly" / "features" / "existing"
    new = tmp_path / "tower" / "features" / "existing"
    old.mkdir(parents=True)
    new.mkdir(parents=True)
    (old / "BOARD.json").write_text("local")
    (old / "spec.md").write_text("original")
    (new / "spec.md").write_text("updated")
    migrate_project(tmp_path)
    migrate_project(tmp_path)
    assert (new / "BOARD.json").read_text() == "local"
    assert (new / "spec.md").read_text() == "updated"
