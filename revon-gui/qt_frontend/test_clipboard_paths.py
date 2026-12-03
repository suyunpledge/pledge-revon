import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import QMimeData, QUrl

from .clipboard_paths import paste_payload


class ClipboardPathTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.a, self.b = self.folder / 'first with space.md', self.folder / '图表 #1.txt'
        for path in (self.a, self.b):
            path.write_text(path.stem, encoding='utf-8')
        self.mime = QMimeData()

    def test_only_complete_existing_local_file_references_convert(self):
        for text in (f'"{self.a}"\r\n"{self.b}"', f'"{self.a}" "{self.b}"',
                     f'{self.a.as_uri()}\n{self.b.as_uri()}'):
            self.mime.setText(text)
            self.assertEqual(paste_payload(self.mime, True), {'paths': [str(self.a), str(self.b)]})
            self.assertEqual(paste_payload(self.mime, False), {})
        for text in (f'please review {self.a}', f'{self.a}\nadditional text', str(self.folder), 'file://server/share/remote.md'):
            self.mime.setText(text)
            self.assertEqual(paste_payload(self.mime, True), {})
        self.mime.setText('./' + self.b.name)
        self.assertEqual(paste_payload(self.mime, True), {})
        self.assertEqual(paste_payload(self.mime, True, str(self.folder))['paths'], [str(self.b)])

    def test_file_manager_references_preserve_order_dedupe_and_paste_as_text_when_disabled(self):
        self.mime.setUrls([QUrl.fromLocalFile(str(p)) for p in (self.a, self.b, self.a)])
        self.assertEqual(paste_payload(self.mime, True)['paths'], [str(self.a), str(self.b)])
        self.assertEqual(list(map(Path, paste_payload(self.mime, False)['text'].splitlines())), [self.a, self.b, self.a])
        self.mime.setUrls([QUrl.fromLocalFile(str(self.a)), QUrl('https://example.test/file')])
        self.assertEqual(paste_payload(self.mime, True), {})

    def test_rejected_batch_preserves_existing_chat_attachments(self):
        from ._test_app import APP
        from .controller import ChatController
        ctl = ChatController(self.folder, demo=True)
        self.addCleanup(ctl.shutdown)
        for mode in ('chat', 'work'):
            ctl.setConversationMode(mode)
            self.assertTrue(ctl.addPastedFiles([str(self.a)]))
            binary = self.folder / 'data.bin'
            binary.write_bytes(b'a\x00b')
            self.assertFalse(ctl.addPastedFiles([str(self.b), str(binary)]))
            self.assertEqual(ctl.attachments, [self.a.name])
            self.assertTrue(ctl.addPastedFiles([str(self.a), str(self.b)]))
            self.assertEqual(ctl.attachments, [self.a.name, self.b.name])
            ctl.removeAttachment(1)
