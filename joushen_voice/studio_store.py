"""Private local workspace state for the isolated review-only M3 prototype."""
from __future__ import annotations
from contextlib import contextmanager
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
import uuid
from .zero_cost import PolicyError, local_path

MAX_PROJECTS = 100
MAX_SCRIPT = 20_000
INTEGRATIONS = ("none", "film", "podcast")
STATES = ("draft", "review")


def text_field(value, limit, *, required=False):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()) or "\x00" in value:
        raise PolicyError("Invalid project field")
    return value.strip() if required else value


def private_directory(value: str | Path) -> Path:
    directory = local_path(value, directory=True)
    repo = Path(__file__).resolve().parents[1]
    if directory.is_relative_to(repo):
        raise PolicyError("Studio state must be outside repository")
    if os.name == "posix" and directory.stat().st_mode & 0o077:
        raise PolicyError("Studio state directory must be owner-private (chmod 700)")
    return directory


class StudioStore:
    def __init__(self, directory):
        self.root = private_directory(directory)
        self.path = self.root / "studio.sqlite3"
        if self.path.is_symlink():
            raise PolicyError("Database symlink prohibited")
        if not self.path.exists():
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600)
                os.close(fd)
            except FileExistsError:
                raise PolicyError("Concurrent database creation") from None
        if not self.path.is_file() or (os.name == "posix" and self.path.stat().st_mode & 0o077):
            raise PolicyError("Database must be a private regular file")
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS projects (
             id TEXT PRIMARY KEY, title TEXT NOT NULL, script TEXT NOT NULL, integration TEXT NOT NULL,
             state TEXT NOT NULL, revision INTEGER NOT NULL, updated_at TEXT NOT NULL, source TEXT NOT NULL)""")
            if db.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0:
                self._insert(db, "diras · V5 review", "film", "v5_redacted")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=3)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _stamp():
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def _insert(self, db, title, integration, source="user_draft"):
        ident = uuid.uuid4().hex
        db.execute("INSERT INTO projects VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   (ident, title, "", integration, "draft", 1, self._stamp(), source))
        return dict(db.execute("SELECT * FROM projects WHERE id=?", (ident,)).fetchone())

    def list_projects(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM projects ORDER BY updated_at DESC, id")]

    def create(self, payload):
        if not isinstance(payload, dict) or set(payload) != {"title", "integration"}:
            raise PolicyError("Unsupported project fields")
        title = text_field(payload["title"], 120, required=True)
        integration = payload["integration"]
        if integration not in INTEGRATIONS:
            raise PolicyError("Invalid integration")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT COUNT(*) FROM projects").fetchone()[0] >= MAX_PROJECTS:
                raise PolicyError("Project limit reached")
            return self._insert(db, title, integration)

    def update(self, payload):
        if not isinstance(payload, dict) or set(payload) != {"id", "title", "script", "integration", "state", "revision"}:
            raise PolicyError("Unsupported update fields")
        ident = payload["id"]
        if not isinstance(ident, str) or len(ident) != 32 or any(c not in "0123456789abcdef" for c in ident):
            raise PolicyError("Invalid project ID")
        title = text_field(payload["title"], 120, required=True)
        script = text_field(payload["script"], MAX_SCRIPT)
        integration, state, revision = payload["integration"], payload["state"], payload["revision"]
        if integration not in INTEGRATIONS or state not in STATES or type(revision) is not int or revision < 1:
            raise PolicyError("Invalid project state or revision")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT revision FROM projects WHERE id=?", (ident,)).fetchone()
            if row is None or row[0] != revision:
                raise PolicyError("Project revision conflict")
            db.execute("UPDATE projects SET title=?,script=?,integration=?,state=?,revision=revision+1,updated_at=? WHERE id=?",
                       (title, script, integration, state, self._stamp(), ident))
            return dict(db.execute("SELECT * FROM projects WHERE id=?", (ident,)).fetchone())
