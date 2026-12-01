import hashlib
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import QUrl
from revon_client import ChatMessage
from . import work_png
from .output_preview import resolve_outputs
from .visual_tools import call


class WorkPngTests(unittest.TestCase):
    def test_selected_bytes_session_scope_and_sidebar_after_source_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            workspace = root / 'workspace'
            workspace.mkdir()
            folder = root / 'gui'
            path = workspace / '船.png'
            Image.new('RGB', (12, 10), 'blue').save(path)
            selected = work_png.select(path)
            original = path.read_bytes()
            inputs, refs = work_png.publish(folder, [selected])
            ref = inputs[0]['path']
            self.assertNotIn(str(workspace), str(inputs))
            message = ChatMessage('user', '看看图', work_pngs=refs)
            self.assertNotIn(str(path), str(message.to_dict()))
            restored = ChatMessage.from_session_dict(message.to_session_dict())
            self.assertEqual(work_png.session_refs([restored]), refs)
            def inspect(uploads):
                return call(('visual', 'inspect_image_layout'), {'path': ref, 'object_layout':
                    {'objects': [{'id': 'boat', 'label': 'boat'}]}}, workspace, folder, threading.Event(), uploads=uploads)
            self.assertFalse(inspect({})['ok'])
            def displayed():
                rows = resolve_outputs(workspace, [ref], uploads=refs, folder=folder)
                self.assertEqual(rows[0]['name'], path.name)
                return Path(QUrl(rows[0]['url']).toLocalFile())
            self.assertEqual(displayed(), path)
            Image.new('RGB', (9, 8), 'red').save(path)
            with patch('qt_frontend.object_layout.local_vision_model', return_value='test'), patch(
                    'qt_frontend.object_layout.observations', return_value=[]):
                receipt = inspect(refs)
            self.assertTrue(receipt['ok'])
            self.assertEqual((receipt['width'], receipt['height']), (12, 10))
            self.assertEqual(receipt['files'], [ref])
            self.assertEqual(receipt['object_report']['selected_sha256'], hashlib.sha256(original).hexdigest())
            self.assertEqual(displayed().read_bytes(), original)
            self.assertEqual(resolve_outputs(workspace, [ref]), [])
            work_png.snapshot_path(folder, ref).write_bytes(path.read_bytes())
            self.assertFalse(inspect(refs)['ok'])
            self.assertEqual(resolve_outputs(workspace, [ref], uploads=refs, folder=folder), [])
            work_png.publish(folder, [selected])
            self.assertEqual(displayed().read_bytes(), original)

    def test_reject_non_png_and_animation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'photo.png'
            Image.new('RGB', (4, 4)).save(path, 'JPEG')
            with self.assertRaises(ValueError):
                work_png.select(path)
            Image.new('RGB', (4, 4)).save(path, save_all=True, append_images=[Image.new('RGB', (4, 4), 'red')])
            with self.assertRaises(ValueError):
                work_png.select(path)

