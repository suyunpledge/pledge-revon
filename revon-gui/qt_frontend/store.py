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
        self._index_path = self.folder / "session-catalogue-v1.json"
        self._index_loaded = False
        self._index_dirty = False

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

    @staticmethod
    def _indexed_entry(entry, stamp):
        if (not isinstance(entry, list) or len(entry) != 3 or entry[0] != list(stamp)
                or not isinstance(entry[1], bool) or not isinstance(entry[2], list)):
            return None
        for row in entry[2]:
            if (not isinstance(row, dict) or row.keys() != {"id", "title", "updated"}
                    or not isinstance(row["id"], str) or not row["id"]
                    or not isinstance(row["title"], str)
                    or type(row["updated"]) not in (float, int)
                    or row["updated"] != SessionStore._updated(row)):
                return None
        if entry[2] and not entry[1]:
            return None
        return stamp, entry[1], entry[2]

    def flush_session_index(self):
        """Checkpoint disposable sidebar metadata after the last transcript write."""
        if self._index_dirty:
            data = {path.relative_to(self.home).as_posix(): [stamp, visible, rows]
                    for path, (stamp, visible, rows) in self._summaries.items()}
            try:
                self.atomic(self._index_path, data)
            except OSError:
                return
            self._index_dirty = False

    def _catalogue(self, *, full=False):
        merged = {}
        current = {}
        saved = None
        if not self._index_loaded:
            data = self.read(self._index_path, {})
            saved = data if isinstance(data, dict) else {}
            self._index_loaded = True

        def collect(path, stat, legacy=False):
            stamp = (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino)
            cached = self._summaries.get(path)
            if saved is not None and not full:
                # Only consult an entry for a source we just enumerated and stat'ed.
                cached = self._indexed_entry(saved.get(path.relative_to(self.home).as_posix()), stamp)
            if full or cached is None or cached[0] != stamp:
                data = self.read(path, None)
                if data is None:
                    return False  # Retry an unreadable file on the next refresh.
                self._index_dirty = True
                summaries = []
                for row in self._rows(data, legacy):
                    summary = {"id": str(row["id"]), "title": str(row.get("title", "对话")),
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
                            # Windows DirEntry.stat() omits file identity. Keep the real
                            # inode so an atomic replacement with preserved times is seen.
                            stat = os.stat(entry.path) if os.name == "nt" else entry.stat()
                            collect(Path(entry.path), stat)
                        except OSError:
                            continue  # A different window can remove or replace a session.
        except OSError:
            pass
        if len(current) != len(saved if saved is not None else self._summaries):
            self._index_dirty = True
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
