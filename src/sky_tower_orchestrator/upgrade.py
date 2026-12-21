"""One-time Pathly import. Also shipped standalone for pre-setup Electron startup."""

import argparse
from contextlib import closing
from pathlib import Path
import os
import re
import shutil
import sqlite3
import tempfile


def _artifact_path(value: str) -> str:
    # Leave project roots, feature names, historical messages and arbitrary URLs alone.
    return re.sub(
        r"(^|[/\\])pathly(?=[/\\](?:features|plans|project|goals|board-artifacts|lessons|pipeline-walkthrough|explorations|debugs|fixes|\.uploads)[/\\])",
        r"\1tower",
        value,
        count=1,
    )


def _snapshot(old: Path, new: Path) -> None:
    # SQLite backup includes committed WAL pages, unlike copying the .db file.
    with (
        closing(sqlite3.connect(old.as_uri() + "?mode=ro", uri=True)) as src,
        closing(sqlite3.connect(new)) as dst,
    ):
        src.backup(dst)
        dst.create_function("new_path", 1, _artifact_path)
        for table, column, statement in (
            (
                "comms_artifacts",
                "path",
                "UPDATE comms_artifacts SET path=new_path(path) WHERE path LIKE '%pathly%'",
            ),
            (
                "comms_messages",
                "artifact_path",
                "UPDATE comms_messages SET artifact_path=new_path(artifact_path) WHERE artifact_path LIKE '%pathly%'",
            ),
            (
                "stage_artifacts",
                "path",
                "UPDATE stage_artifacts SET path=new_path(path) WHERE path LIKE '%pathly%'",
            ),
        ):
            columns = {r[1] for r in dst.execute(f"PRAGMA table_info({table})")}
            if column in columns:
                dst.execute(statement)
        dst.commit()
        if dst.execute("PRAGMA quick_check").fetchone() != ("ok",):
            raise RuntimeError("Sky Tower database verification failed")
    new.chmod(0o600)


def migrate_home(home: Path) -> None:
    old, new = home / ".pathly", home / ".sky-tower"
    if (new / "tower.db").exists() or (new / ".imported").exists() or not old.is_dir():
        return
    if new.exists() and any(new.iterdir()):
        raise FileExistsError(f"Back up and move the incomplete {new} before importing")
    with tempfile.TemporaryDirectory(dir=home, prefix=".tower-import-") as tmp:
        stage = Path(tmp) / "home"
        stage.mkdir(mode=0o700)
        for item in old.iterdir():
            if item.name == "chief" or item.name.startswith(("pathly.db", "fsm.log")):
                continue  # transient sessions, old logs and backups remain in place
            if item.is_symlink():
                raise ValueError(f"Cannot import symlink {item}")
            dest = stage / item.name
            if item.is_dir():
                shutil.copytree(item, dest, symlinks=True)
            elif item.is_file():
                shutil.copy2(item, dest)
                dest.chmod(0o600)
        if (old / "pathly.db").is_file():
            _snapshot(old / "pathly.db", stage / "tower.db")
        (stage / ".imported").touch()
        if new.exists():
            new.rmdir()  # refuses to replace a populated destination
        stage.rename(new)


def migrate_project(root: Path) -> None:
    """Import missing files, including ignored local boards after a Git rename."""
    old, new = root / "pathly", root / "tower"
    if not old.is_dir():
        return
    for item in old.rglob("*"):
        rel = item.relative_to(old)
        dest = new / rel
        if item.is_symlink() or not item.is_file() or dest.exists():
            continue
        if not dest.resolve().is_relative_to(root.resolve() / "tower"):
            raise ValueError(f"Refusing to write through a project symlink: {rel}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with item.open("rb") as src, dest.open("xb") as dst:
            shutil.copyfileobj(src, dst)


def main() -> None:
    parser = argparse.ArgumentParser(description="Import Pathly data into Sky Tower")
    parser.add_argument("--project", type=Path, action="append", default=[])
    args = parser.parse_args()
    migrate_home(Path.home())
    for root in args.project:
        migrate_project(root)


if __name__ == "__main__":
    main()
