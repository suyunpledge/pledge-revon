"""Read existing revon history; keep Qt writes in per-session atomic files.

The existing Tk application may still be open. It rewrites sessions.json as a
whole, so the Qt frontend must not race it or lose new conversations on its exit.
"""
import json
import os
from pathlib import Path
import tempfile
import time

from revon.secrets import redact


class SessionStore:
    def __init__(self, home):
        self.home = Path(home)
        self.folder = self.home / "gui" / "qt"
        self._summaries = {}

    @staticmethod
    def read(path, default):
        try:
            return json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return default

    @staticmethod
    def atomic(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                             prefix=".qt-", delete=False) as out:
                temporary = Path(out.name)
                json.dump(redact(data), out, ensure_ascii=False, indent=2)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    @staticmethod
    def _rows(data, legacy):
        rows = data.get("sessions", []) if legacy and isinstance(data, dict) else data
        rows = rows if legacy else [rows]
        return (row for row in (rows if isinstance(rows, list) else [])
                if isinstance(row, dict) and row.get("id") and isinstance(row.get("messages"), list))

    @staticmethod
    def _updated(row):
        try:
            updated = float(row.get("updated", 0))
            time.localtime(updated)
            return updated
        except (TypeError, ValueError, OverflowError, OSError):
            return 0

    def _catalogue(self, *, full=False):
        merged = {}
        current = {}

        def collect(path, stat, legacy=False):
            stamp = (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino)
            cached = self._summaries.get(path)
            if full or cached is None or cached[0] != stamp:
                data = self.read(path, None)
                if data is None:
                    return False  # Retry an unreadable file on the next refresh.
                summaries = []
                for row in self._rows(data, legacy):
                    summary = {"id": str(row["id"]), "title": row.get("title", "对话"),
                               "updated": self._updated(row)}
                    summaries.append(summary)
                    if full:
                        merged[summary["id"]] = ({**row, "updated": summary["updated"]}, path, legacy)
                cached = (stamp, bool(data), summaries)
            current[path] = cached
            if not full:
                for row in cached[2]:
                    merged[row["id"]] = (row, path, legacy)
            return cached[1]

        for path in (self.home / "gui" / "sessions.json", self.home / "gui-sessions.json"):
            try:
                if collect(path, path.stat(), legacy=True):
                    break
            except OSError:
                continue
        try:
            with os.scandir(self.folder / "sessions") as files:
                for entry in files:
                    if os.path.normcase(entry.name).endswith(".json"):
                        try:
                            collect(Path(entry.path), entry.stat())
                        except OSError:
                            continue  # A different window can remove or replace a session.
        except OSError:
            pass
        self._summaries = current
        return merged

    def sessions(self):
        rows = (row for row, _, _ in self._catalogue(full=True).values())
        return sorted(rows, key=lambda row: row["updated"], reverse=True)

    def session_summaries(self):
        """Build the sidebar without retaining transcripts or decoding unchanged files."""
        rows = (row.copy() for row, _, _ in self._catalogue().values())
        return sorted(rows, key=lambda row: row["updated"], reverse=True)

    def load_session(self, sid):
        source = self._catalogue().get(str(sid))
        if source is None:
            return None
        _, path, legacy = source
        # Read the selected transcript from disk, including legacy files with multiple sessions.
        found = None
        for row in self._rows(self.read(path, None), legacy):
            if str(row["id"]) == str(sid):
                found = {**row, "updated": self._updated(row)}
        return found

    @staticmethod
    def safe_id(sid):
        # Never turn a legacy session's arbitrary identifier into a path.
        import hashlib
        return hashlib.sha256(str(sid).encode()).hexdigest()

    def save_session(self, entry):
        self.atomic(self.folder / "sessions" / (self.safe_id(entry["id"]) + ".json"), entry)

    def draft(self, sid):
        data = self.read(self.folder / "drafts" / (self.safe_id(sid) + ".json"), {})
        return str(data.get("text", "")) if isinstance(data, dict) else ""

    def save_draft(self, sid, text):
        self.atomic(self.folder / "drafts" / (self.safe_id(sid) + ".json"), {"text": text})

    def preferences(self):
        data = self.read(self.folder / "preferences.json", {})
        return data if isinstance(data, dict) else {}

    def save_preferences(self, data):
        self.atomic(self.folder / "preferences.json", data)
