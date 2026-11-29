"""Prepare the locked Windows x64 desktop build host or private plugin runtimes."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tarfile
import tempfile
import urllib.request
import zipfile


LOCK = Path(__file__).resolve().parents[1] / "revon-gui/desktop/installer/runtimes.lock.json"


def archive(cache, url, digest):
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / url.rsplit("/", 1)[1]
    if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == digest:
        return target
    with tempfile.TemporaryDirectory(dir=cache) as stage:
        path = Path(stage) / "download"
        with urllib.request.urlopen(url, timeout=90) as response, path.open("wb") as out:
            shutil.copyfileobj(response, out)
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unexpected release checksum for {target.name}")
        path.replace(target)
    return target


def build_host(dest, cache, release):
    # This interpreter is for PyInstaller. Only its frozen runtime ships.
    target = dest / ("cpython-" + release["sha256"][:16])
    if not (target / "python.exe").is_file():
        dest.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest) as staging:
            with tarfile.open(archive(cache, release["build_archive"], release["sha256"])) as src:
                src.extractall(staging, filter="data")
            (Path(staging) / "python").rename(target)
    return target / "python.exe"


def prepare(dest, cache):
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    py, node, ts = (lock[key]["version"] for key in ("python", "node", "typescript"))
    py_url = f"https://www.python.org/ftp/python/{py}/python-{py}-embed-amd64.zip"
    node_dir = f"node-v{node}-win-x64"
    node_url = f"https://nodejs.org/dist/v{node}/{node_dir}.zip"
    ts_url = f"https://registry.npmjs.org/typescript/-/typescript-{ts}.tgz"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as stage:
        tmp = Path(stage)
        new = tmp / "runtimes"
        new.mkdir()
        # Keep the embedded ._pth, standard library, and upstream license files.
        with zipfile.ZipFile(archive(cache, py_url, lock["python"]["sha256"])) as src:
            src.extractall(new / "python")
        (new / "node").mkdir()
        with zipfile.ZipFile(archive(cache, node_url, lock["node"]["sha256"])) as src:
            for leaf in ("node.exe", "LICENSE"):
                with src.open(f"{node_dir}/{leaf}") as data, (new / "node" / leaf).open("wb") as out:
                    shutil.copyfileobj(data, out)
        with tarfile.open(archive(cache, ts_url, lock["typescript"]["sha256"])) as src:
            src.extractall(tmp, filter="data")
        (tmp / "package").rename(new / "typescript")
        (new / "tsc.cmd").write_bytes(b'@"%~dp0node\\node.exe" "%~dp0typescript\\bin\\tsc" %*\r\n')
        shutil.copyfile(LOCK, new / "versions.json")
        old = tmp / "previous"
        if dest.exists():
            if set(p.name for p in dest.iterdir()) - set(p.name for p in new.iterdir()):
                raise ValueError(f"Not a private runtime staging directory: {dest}")
            dest.rename(old)
        try:
            new.rename(dest)
        except OSError:
            if old.exists():
                old.rename(dest)
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--build-host", action="store_true", help="Stage the pinned CPython for freezing the desktop")
    args = parser.parse_args()
    if args.build_host:
        lock = json.loads(LOCK.read_text(encoding="utf-8"))
        print(build_host(args.destination, args.cache, lock["desktop_python"]))
    else:
        prepare(args.destination, args.cache)
