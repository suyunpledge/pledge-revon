"""Sidebar inventory must stay current without rereading every transcript."""
import tempfile
import unittest
from unittest.mock import patch

from .store import SessionStore


class SessionCatalogueTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = SessionStore(folder.name)

    @staticmethod
    def row(sid, title, updated):
        return {"id": sid, "title": title, "updated": updated,
                "messages": [{"role": "user", "content": "body: " + title}]}

    def test_warm_sidebar_reads_no_bodies_and_selection_only_reads_its_transcript(self):
        for index in range(5):
            self.store.save_session(self.row(index + 1, str(index), index))
        latest = self.store.session_summaries()[0]
        self.assertEqual(latest, {"id": "5", "title": "4", "updated": 4})
        with patch.object(self.store, "read", wraps=self.store.read) as read:
            self.assertEqual(len(self.store.session_summaries()), 5)
            read.assert_not_called()
            self.assertEqual(self.store.load_session("2")["messages"][0]["content"], "body: 1")
            self.assertEqual([call.args[0].name for call in read.call_args_list], [self.store.safe_id("2") + ".json"])

    def test_another_window_adds_edits_or_removes_a_session(self):
        other = SessionStore(self.store.home)
        other.save_session(self.row("one", "old title", 1))
        self.assertEqual(self.store.session_summaries()[0]["title"], "old title")
        other.save_session(self.row("one", "new title", 3))
        other.save_session(self.row("two", "second", 2))
        self.assertEqual([s["title"] for s in self.store.session_summaries()], ["new title", "second"])
        self.assertEqual(self.store.load_session("one")["messages"][0]["content"], "body: new title")
        (other.folder / "sessions" / (other.safe_id("one") + ".json")).unlink()
        self.assertIsNone(self.store.load_session("one"))
        self.assertEqual([s["id"] for s in self.store.session_summaries()], ["two"])

    def test_legacy_fallback_and_noncanonical_qt_files_keep_existing_precedence(self):
        primary = self.store.home / "gui" / "sessions.json"
        fallback = self.store.home / "gui-sessions.json"
        self.store.atomic(fallback, {"sessions": [self.row("old", "fallback", 2)]})
        self.assertEqual(self.store.load_session("old")["title"], "fallback")
        self.store.atomic(primary, {"sessions": []})
        self.assertEqual(self.store.session_summaries(), [])
        self.store.atomic(primary, [self.row("old", "legacy", "bad timestamp")])
        imported = self.store.folder / "sessions" / "imported.json"
        self.store.atomic(imported, self.row("old", "Qt version", 4))
        self.assertEqual(self.store.load_session("old")["title"], "Qt version")
        self.assertIn("messages", self.store.sessions()[0])
        imported.write_text("broken JSON", encoding="utf-8")
        self.assertEqual(self.store.load_session("old")["updated"], 0)
        self.assertEqual(self.store.session_summaries()[0]["title"], "legacy")
