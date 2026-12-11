"""Regression tests for the Windows release process tree and model-load gate."""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path

AVAILABLE = os.name == "nt" and all(
    importlib.util.find_spec(module) for module in ("win32job", "psutil")
)
if AVAILABLE:
    from windows_release_memory import MIB, exclusive, loading, measure


@unittest.skipUnless(AVAILABLE, "requires the Windows release QA environment")
class ReleaseMemoryTests(unittest.TestCase):
    def test_install_peaks_belong_to_their_own_time_intervals(self):
        from datetime import datetime

        from windows_release_memory import install_phases

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stamp = "2026-12-11 09:00:"
            log = root / "install.log"
            log.write_text(
                stamp
                + "00.000   Log opened. (Time zone: UTC+05:30)\n"
                + stamp
                + "01.000   Starting the installation process.\n"
                + stamp
                + "03.000   Successfully installed the file.\n"
                + stamp
                + "04.000   Parameters: -m qt_frontend.chart_fonts\n"
                + stamp
                + "06.000   Process exit code: 0\n",
                encoding="utf-8-sig",
            )
            base = datetime.fromisoformat(stamp + "00+05:30").timestamp()
            (root / "install-readback.json").write_text(
                json.dumps(
                    {
                        "setup_start": base - 0.5,
                        "start": base + 7,
                        "end": base + 9,
                        "files": 6117,
                    }
                )
            )
            samples = [(0, 999, 0), (2, 42, 0), (5, 827, 785), (8, 19, 0)]
            (root / "install-1.jsonl").write_text(
                "\n".join(
                    json.dumps(
                        {
                            "epoch": base + at,
                            "tree_private_bytes": total,
                            "font_peak_bytes": font,
                        }
                    )
                    for at, total, font in samples
                )
            )
            phases = install_phases(root, "install-1")
            self.assertEqual(phases["inno_startup"]["seconds"], 1.5)
            self.assertEqual(phases["inno_startup"]["sampled_tree_peak_bytes"], 999)
            self.assertEqual(phases["inno_unpack"]["sampled_tree_peak_bytes"], 42)
            self.assertEqual(phases["inno_finish"]["seconds"], 4)
            self.assertEqual(phases["inno_finish"]["sampled_tree_peak_bytes"], 827)
            self.assertEqual(phases["font_index"]["worker_peak_bytes"], 785)
            self.assertEqual(
                phases["readback"],
                {
                    "files": 6117,
                    "seconds": 2,
                    "samples": 1,
                    "sampled_tree_peak_bytes": 19,
                },
            )
            log.write_text(
                log.read_text(encoding="utf-8-sig").replace(
                    "exit code: 0", "exit code: 1"
                ),
                encoding="utf-8-sig",
            )
            with self.assertRaisesRegex(RuntimeError, "Font indexing failed"):
                install_phases(root, "install-1")

    def test_short_lived_child_peak_is_counted_after_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            child = "import time; a=bytearray(32*1024**2); time.sleep(.02)"
            launcher = f"import subprocess,sys; subprocess.run([sys.executable,'-c',{child!r}],check=True)"
            result = measure(
                "probe", [sys.executable, "-c", launcher], root, os.environ
            )
            self.assertEqual(result["status"], "passed")
            self.assertGreater(result["peak_tree_private_bytes"], 32 * MIB)
            self.assertGreater(result["min_headroom_bytes"], 0)
            self.assertTrue((root / "probe-1.jsonl").read_text().strip())

    def test_child_failure_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaisesRegex(RuntimeError, "exited with 7"):
                measure(
                    "probe",
                    [sys.executable, "-c", "raise SystemExit(7)"],
                    root,
                    os.environ,
                )
            self.assertEqual(
                json.loads((root / "probe-1.json").read_text())["status"], "failed"
            )

    def test_separate_process_cannot_enter_occupied_model_gate(self):
        name = "Local\\Revon.QA.Test." + uuid.uuid4().hex
        child = (
            "from pathlib import Path\nfrom windows_release_memory import exclusive\n"
            "Path('attempt').touch()\nwith exclusive("
            + repr(name)
            + "): Path('ready').touch()"
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = dict(os.environ, PYTHONPATH=str(Path(__file__).parent))
            with exclusive(name):
                proc = subprocess.Popen(
                    [sys.executable, "-c", child], cwd=root, env=env
                )
                try:
                    deadline = time.monotonic() + 6
                    while not (root / "attempt").exists():
                        if proc.poll() is not None or time.monotonic() >= deadline:
                            self.fail("Gate probe did not start")
                        time.sleep(0.03)
                    self.assertFalse((root / "ready").exists())
                except BaseException:
                    proc.kill()
                    proc.wait()
                    raise
            self.assertEqual(proc.wait(6), 0)
            self.assertTrue((root / "ready").is_file())

    def test_resident_models_can_stay_running(self):
        stable = {(11, 1.0): 256 * MIB}
        self.assertFalse(loading(stable, stable))
        self.assertTrue(loading({(11, 2.0): 256 * MIB}, stable))
        self.assertTrue(loading({(11, 1.0): 321 * MIB}, stable))

    def test_resume_checks_offset_and_complete_release_digest(self):
        import hashlib
        from types import SimpleNamespace
        from unittest.mock import MagicMock, patch

        import requests
        from windows_release import download

        def interrupted(_size):
            yield b"abc"
            raise requests.ConnectionError("closed")

        def response(status, blocks):
            result = MagicMock()
            result.__enter__.return_value = result
            result.status_code = status
            result.iter_content.side_effect = blocks
            return result

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "published.json"
            digest = "sha256:" + hashlib.sha256(b"abcdef").hexdigest()
            path.write_text(
                json.dumps(
                    {
                        "url": "https://github.com/suyunpledge/pledge-revon/releases/tag/test",
                        "sha": "commit",
                        "tag": "test",
                        "assets": {"Setup.exe": [6, digest]},
                    }
                )
            )
            args = SimpleNamespace(receipt=path, source_sha="commit")
            for start in (3, 2):
                second = response(206, lambda _: iter([b"def"]))
                second.headers = {"Content-Range": f"bytes {start}-5/6"}
                with (
                    patch(
                        "requests.get", side_effect=[response(200, interrupted), second]
                    ) as get,
                    patch("time.sleep"),
                ):
                    if start == 3:
                        download(args)
                    else:
                        with self.assertRaisesRegex(ValueError, "wrong offset"):
                            download(args)
                    self.assertEqual(
                        get.call_args.kwargs["headers"]["Range"], "bytes=3-"
                    )
