"""Run with the installed revon-python.exe to verify the Windows x64 runtime bundle."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile


def verify():
    from revon.model3d import contact_sheet, native_preview
    from revon.model3d.mesh import box

    root = Path(sys.executable).resolve().parent / "runtimes"
    versions = json.loads((root / "versions.json").read_text(encoding="utf-8"))
    assert platform.python_version() == versions["desktop_python"]["version"]
    assert sys.maxsize > 2**32 and sys.platform == "win32"
    env = {k: v for k, v in os.environ.items() if k.upper() in {"SYSTEMROOT", "WINDIR", "TMP", "TEMP"}}
    env["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
    py = root / "python/python.exe"
    node = root / "node/node.exe"
    with tempfile.TemporaryDirectory(prefix="revon runtime ") as work:
        def run(*args):
            return subprocess.check_output(args, cwd=work, env=env, stdin=subprocess.DEVNULL,
                                           stderr=subprocess.STDOUT, text=True, timeout=45).strip()

        assert run(py, "-I", "-c", "import sqlite3, ssl, platform; print(platform.python_version())") == versions["python"]["version"]
        assert run(node, "--version") == "v" + versions["node"]["version"]
        # Exercise the launcher with spaces and without a developer environment.
        assert run(root / "tsc.cmd", "--version") == "Version " + versions["typescript"]["version"]
        source = Path(work) / "example.ts"
        source.write_text("enum State { Ready = 42 }\nconsole.log(State.Ready);", encoding="utf-8")
        run(root / "tsc.cmd", "--strict", "--target", "ES2022", "example.ts")
        assert run(node, "example.js") == "42"
        source.write_text("const n: number = 'wrong';", encoding="utf-8")
        try:
            run(root / "tsc.cmd", "--noEmit", "example.ts")
        except subprocess.CalledProcessError as exc:
            assert "TS2322" in exc.output
        else:
            raise AssertionError("TypeScript compiler accepted a type error")

    native = versions["native_preview"]
    from difflib import SequenceMatcher
    from revon import line_diff
    diff_library = Path(line_diff.__file__).with_name("line-diff-win-x64.dll")
    assert hashlib.sha256(diff_library.read_bytes()).hexdigest() == versions["native_line_diff"]["sha256"]
    before = [str(i) for i in range(512)]
    after = before[:20] + ["changed"] + before[21:]
    assert line_diff._native_blocks(before, after) == SequenceMatcher(None, before, after).get_matching_blocks()
    library = Path(native_preview.__file__).with_name("preview-win-x64.dll")
    assert hashlib.sha256(library.read_bytes()).hexdigest() == native["sha256"]
    dll = ctypes.CDLL(str(library))
    for entry in ("revon_project", "revon_raster"):
        getattr(dll, f"{entry}_v{native['abi']}")
    assert native_preview.load() is not None
    mesh = box(7, 5, 2)
    assert contact_sheet(mesh, 64, backend="native") == contact_sheet(mesh, 64, backend="python")
    print("runtime-bundle-ok", platform.python_version(), versions["python"]["version"],
          versions["node"]["version"], versions["typescript"]["version"], native["standard"])


if __name__ == "__main__":
    verify()
