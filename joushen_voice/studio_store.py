"""Private local workspace state for the isolated review-only M3 prototype."""
from __future__ import annotations
from contextlib import contextmanager
from datetime import datetime, timezone
import os
import json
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
            db.execute("""CREATE TABLE IF NOT EXISTS direction_drafts (
             project_id TEXT PRIMARY KEY, project_revision INTEGER NOT NULL, draft_json TEXT NOT NULL)""")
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

    def direction(self, payload, *, save=False, handoff=False, reference=False):
        from .direction import validate_draft, draft_record, recorded_reference
        from .handoff import TARGETS
        fields = {"id", "revision", "draft"} if save else {"id", "revision", "receipt", "attested"} if reference else {"id", "revision"}
        if not isinstance(payload, dict) or set(payload) != fields or type(payload["revision"]) is not int:
            raise PolicyError("Invalid direction request")
        ident = payload["id"]
        if not isinstance(ident, str) or len(ident)!=32 or any(c not in "0123456789abcdef" for c in ident):
            raise PolicyError("Invalid project ID")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE" if save else "BEGIN")
            row = db.execute("SELECT * FROM projects WHERE id=?", (ident,)).fetchone()
            if row is None or row["revision"] != payload["revision"]:
                raise PolicyError("Project revision conflict")
            project=dict(row)
            existing=db.execute("SELECT * FROM direction_drafts WHERE project_id=?", (ident,)).fetchone()
            if save:
                draft=validate_draft(payload["draft"],project["source"]=="v5_redacted")
                revision=project["revision"]+1
                db.execute("UPDATE projects SET revision=?,updated_at=? WHERE id=?", (revision,self._stamp(),ident))
                db.execute("INSERT INTO direction_drafts VALUES (?,?,?) ON CONFLICT(project_id) DO UPDATE SET project_revision=excluded.project_revision,draft_json=excluded.draft_json",
                           (ident,revision,json.dumps(draft,ensure_ascii=False,allow_nan=False)))
                project=dict(db.execute("SELECT * FROM projects WHERE id=?", (ident,)).fetchone())
                return {"project":project,"direction":draft_record(project,draft,revision)}
            draft=json.loads(existing["draft_json"]) if existing else None
            if draft is not None:
                validate_draft(draft,project["source"]=="v5_redacted")
            record=draft_record(project,draft,existing["project_revision"] if existing else None)
            if reference:
                if not record["current"] or project["source"]!="v5_redacted" or payload["attested"] is not True:
                    raise PolicyError("Current V5 draft and explicit external approval attestation required")
                return recorded_reference(draft,payload["receipt"])
            if handoff:
                if not record["current"] or project["integration"] not in TARGETS:
                    raise PolicyError("Save current direction and select destination")
                # No private text, source hashes, dictionary entries or reviewer identities.
                return {"schema":"joushen.voice.direction-handoff.v1","project_id":ident,
                        "project_revision":project["revision"],"destination":TARGETS[project["integration"]],
                        "clip_count":len(draft["clips"]),
                        "reference_draft_count":sum(bool(r["reference_draft"].strip()) for r in draft["clips"]),
                        "dictionary_entry_count":len(draft["dictionary"]),
                        "reference_status":"draft_only","native_review_status":"pending",
                        "stem_sync_status":"unverified","mode":"zero_cost_local",
                        "generation_authorized":False,"release_authorized":False}
            return record
