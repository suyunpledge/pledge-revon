"""Build, overlay-install, test the Windows desktop and verify an existing release download."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import nullcontext
from pathlib import Path
from urllib.parse import quote

import psutil
from windows_release_memory import (
    MIB,
    exclusive,
    measure,
    wait_for_capacity,
)

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "revon-gui/desktop/installer/build-installer.ps1"


def run(*command, **kwargs):
    return subprocess.run([str(arg) for arg in command], check=True, **kwargs)


def digest(path):
    with path.open("rb") as inp:
        return hashlib.file_digest(inp, "sha256").hexdigest()


def install_command(args, setup):
    return [
        setup,
        "/CURRENTUSER",
        "/VERYSILENT",
        "/SUPPRESSMSGBOXES",
        "/SP-",
        "/NORESTART",
        "/NORESTARTAPPLICATIONS",
        "/DIR=" + str(args.install_dir),
        "/MERGETASKS=desktopicon",
        "/LOG=" + str(args.output / "install.log"),
    ]


def release_receipt(args):
    receipt = json.loads(args.receipt.read_text(encoding="utf-8"))
    if receipt["sha"] != args.source_sha:
        raise ValueError(
            "Source checkout and published release point to different revisions"
        )
    return receipt


def package(args):
    build = args.output / "artifacts"
    cmd = [
        "powershell.exe",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        BUILD,
        "-ArtifactDirectory",
        build,
        "-SourceRoot",
        args.source,
    ]
    if args.frozen_runtime:
        dest = build / "dist/Revon"
        dest.mkdir(exist_ok=True, parents=True)
        for name in ("Revon.exe", "revon-python.exe"):
            shutil.copyfile(args.frozen_runtime / name, dest / name)
        shutil.copytree(
            args.frozen_runtime / "_internal", dest / "_internal", dirs_exist_ok=True
        )
        cmd.append("-SkipPyInstaller")
    for flag, value in (
        ("-Iscc", args.iscc),
        ("-RuntimeCache", args.runtime_cache),
        ("-PythonExe", args.qt_python),
    ):
        if value:
            cmd.extend([flag, value])
    cmd.extend(["-CompressionMonitorPython", sys.executable])
    env = dict(
        os.environ,
        REVON_HOME=str(args.output / "build-home"),
        REVON_QA_MIN_COMMIT_MIB=str(args.min_commit_mib),
        REVON_QA_WAIT_SECONDS=str(args.wait_seconds),
    )
    run(*cmd, env=env)


def checked_setup(args):
    (setup,) = (args.output / "artifacts/output").glob("*.exe")
    file_hash = digest(setup)
    if file_hash != setup.with_suffix(".exe.sha256").read_text().split()[0].lower():
        raise ValueError("Rebuilt installer checksum mismatch")
    return setup, file_hash


def install(args):
    setup, file_hash = checked_setup(args)
    if not (args.install_dir / "Revon.exe").is_file():
        raise ValueError("Overlay install requires an existing Revon installation")
    for proc in psutil.process_iter(["name", "exe"]):
        if (
            proc.info["name"] == "Revon.exe"
            and Path(proc.info["exe"] or "") == args.install_dir / "Revon.exe"
        ):
            raise RuntimeError(
                "Close the existing Revon window before running the update"
            )
    setup_start = time.time()
    run(*install_command(args, setup))
    started = time.time()
    count = verify_install(args, file_hash)
    (args.output / "install-readback.json").write_text(
        json.dumps(
            {
                "setup_start": setup_start,
                "start": started,
                "end": time.time(),
                "files": count,
            }
        ),
        encoding="utf-8",
    )


def verify_install(args, file_hash):
    stage = args.output / "artifacts/dist/Revon"
    if not (stage / "app/BUILD.txt").is_file():
        raise FileNotFoundError("Original staged payload is missing")
    count = 0
    for path in stage.rglob("*"):
        if path.is_file():
            relative = path.relative_to(stage)
            if digest(path) != digest(args.install_dir / relative):
                raise ValueError(f"Installed file mismatch: {relative}")
            count += 1
    metadata = (args.install_dir / "app/BUILD.txt").read_text(encoding="utf-8-sig")
    if "commit " + args.source_sha[:7] not in metadata:
        raise ValueError("Installed BUILD.txt does not identify the target revision")
    print(
        f"Installed and read back {count} files; rebuilt setup SHA-256 {file_hash}",
        flush=True,
    )
    return count


def desktop(args):
    import win32con
    import win32event
    import win32gui
    import win32job
    import win32process
    from win32com.client import Dispatch
    from win32com.shell import shell, shellcon

    desktop_dir = Path(shell.SHGetFolderPath(0, shellcon.CSIDL_DESKTOPDIRECTORY, 0, 0))
    shortcut = desktop_dir / "Revon.lnk"
    if (
        Path(Dispatch("WScript.Shell").CreateShortcut(str(shortcut)).TargetPath)
        != args.install_dir / "Revon.exe"
    ):
        raise ValueError("Desktop shortcut resolves to a different installation")
    existing_pids = set(psutil.pids())
    proc = shell.ShellExecuteEx(
        fMask=shellcon.SEE_MASK_NOCLOSEPROCESS,
        lpFile=str(shortcut),
        nShow=win32con.SW_SHOWNORMAL,
    )["hProcess"]
    pid = win32process.GetProcessId(proc)
    try:
        if (
            pid in existing_pids
            or Path(psutil.Process(pid).exe()) != args.install_dir / "Revon.exe"
        ):
            raise RuntimeError(
                "The desktop shortcut did not create a new installed Revon process"
            )
        job = win32job.OpenJobObject(
            win32job.JOB_OBJECT_QUERY | win32job.JOB_OBJECT_ASSIGN_PROCESS,
            False,
            os.environ["REVON_QA_JOB"],
        )
        try:
            if not win32job.IsProcessInJob(proc, job):
                win32job.AssignProcessToJobObject(job, proc)
        finally:
            job.Close()
        windows = []

        def find_window(hwnd, _):
            if (
                win32gui.IsWindowVisible(hwnd)
                and win32process.GetWindowThreadProcessId(hwnd)[1] == pid
                and win32gui.GetWindowText(hwnd).endswith(" - Revon")
            ):
                windows.append(hwnd)

        deadline = time.monotonic() + 60
        while not windows:
            win32gui.EnumWindows(find_window, None)
            if time.monotonic() > deadline:
                raise TimeoutError("Revon did not open its desktop window")
            time.sleep(0.2)
        if args.desktop_test:
            run(sys.executable, args.desktop_test, str(pid))
        print(f"Desktop shortcut and main window verified (pid {pid})", flush=True)
        windows.clear()
        win32gui.EnumWindows(find_window, None)
        for hwnd in windows:
            win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
        if win32event.WaitForSingleObject(proc, 20000) != win32event.WAIT_OBJECT_0:
            raise TimeoutError("Test desktop did not close normally")
    finally:
        proc.Close()


def download(args):
    import requests

    receipt = release_receipt(args)
    assets = receipt["assets"]
    if not any(n.lower().endswith(".exe") for n in assets):
        raise ValueError("Release receipt is missing its installer")
    base = (
        receipt["url"].split("/releases/tag/")[0]
        + "/releases/download/"
        + quote(receipt["tag"], safe="")
    )
    if not base.startswith(
        "https://github.com/suyunpledge/pledge-revon/releases/download/"
    ):
        raise ValueError("Unexpected release URL")
    for name, (size, expected) in assets.items():
        # Resume completed bytes on a transport interruption. Retain only the digest in memory.
        offset, sha = 0, hashlib.sha256()
        for attempt in range(5):
            headers = {"Accept-Encoding": "identity"}
            if offset:
                headers["Range"] = f"bytes={offset}-"
            try:
                with requests.get(
                    base + "/" + quote(name, safe=""),
                    headers=headers,
                    stream=True,
                    timeout=(15, 55),
                ) as response:
                    response.raise_for_status()
                    if response.status_code == 206:
                        if (
                            response.headers.get("Content-Range")
                            != f"bytes {offset}-{size - 1}/{size}"
                        ):
                            raise ValueError("Download resumed at the wrong offset")
                    elif response.status_code == 200:
                        offset, sha = 0, hashlib.sha256()
                    else:
                        raise ValueError(f"Unexpected status {response.status_code}")
                    for block in response.iter_content(128 * 1024):
                        sha.update(block)
                        offset += len(block)
                        if offset > size:
                            raise ValueError(f"Oversized release asset: {name}")
                if offset == size:
                    break
            except requests.RequestException:
                if attempt == 4:
                    raise
            time.sleep(attempt + 1)
        if offset != size or "sha256:" + sha.hexdigest() != expected:
            raise ValueError(f"Release asset failed verification: {name}")
        print(name, offset, sha.hexdigest(), flush=True)


STAGES = {
    "package": package,
    "install": install,
    "desktop": desktop,
    "download": download,
}


def parse():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        type=Path,
        default=ROOT,
        help="Clean checkout of the release revision",
    )
    for key in ("output", "install-dir", "receipt"):
        parser.add_argument("--" + key, type=Path, required=True)
    for key in ("desktop-test", "iscc", "runtime-cache", "qt-python", "frozen-runtime"):
        parser.add_argument("--" + key, type=Path)
    parser.add_argument(
        "--resume-desktop",
        action="store_true",
        help="Recheck the installed payload and retry a failed desktop gate for an existing release",
    )
    parser.add_argument("--min-commit-mib", type=int, default=1536)
    parser.add_argument("--wait-seconds", type=int, default=600)
    parser.add_argument("--stage", choices=STAGES, help=argparse.SUPPRESS)
    args = parser.parse_args()
    for key, value in vars(args).items():
        if isinstance(value, Path):
            setattr(args, key, value.resolve())
    return args


def main():
    if sys.argv[1:2] == ["model-load"]:
        command = sys.argv[2:]
        if command[:1] == ["--"]:
            command = command[1:]
        if not command:
            raise SystemExit(
                "Usage: windows_release.py model-load -- COMMAND [ARGS...]"
            )
        # The command must return after the engine is ready or its first inference completes.
        with exclusive():
            run(*command)
        return
    args = parse()
    args.source_sha = run(
        "git", "-C", args.source, "rev-parse", "HEAD", capture_output=True, text=True
    ).stdout.strip()
    if args.stage:
        STAGES[args.stage](args)
        return
    # A first publication can supply the receipt after the desktop gate passes.
    receipt = release_receipt(args) if args.receipt.exists() else None
    payload = [
        "revon",
        "revon-gui",
        "bundles",
        "templates",
        "run.py",
        "pyproject.toml",
        "LICENSE",
        "README.md",
        "README.zh.md",
    ]
    dirty = run(
        "git",
        "-C",
        args.source,
        "status",
        "--porcelain",
        "--",
        *payload,
        capture_output=True,
        text=True,
    ).stdout
    if dirty:
        raise ValueError("Release source contains uncommitted payload changes")
    if args.min_commit_mib <= 0 or args.wait_seconds <= 0:
        raise ValueError("Commit reserve and timeout must be positive")
    if not args.resume_desktop:
        args.output.mkdir(parents=True, exist_ok=False)
    tmp = args.output / "tmp"
    tmp.mkdir(exist_ok=args.resume_desktop)
    env = dict(
        os.environ, TMP=str(tmp), TEMP=str(tmp), REVON_QA_OUTPUT=str(args.output)
    )
    results = []
    summary = args.output / "summary.json"
    if args.resume_desktop:
        previous = json.loads(summary.read_text(encoding="utf-8"))
        if (
            not receipt
            or previous["passed"]
            or previous["source"] != args.source_sha
            or previous["tag"] != receipt["tag"]
            or [r["stage"] for r in previous["stages"]] != ["package", "install"]
            or any(r["status"] != "passed" for r in previous["stages"])
        ):
            raise ValueError(
                "Cannot resume a different release or an unverified installation"
            )
        _, file_hash = checked_setup(args)
        verify_install(args, file_hash)
        results.extend(previous["stages"])
    try:
        for name in list(STAGES)[len(results) :]:
            if name == "download":
                (setup,) = (args.output / "artifacts/output").glob("*.exe")
                size = setup.stat().st_size
                expected = (
                    "sha256:"
                    + setup.with_suffix(".exe.sha256").read_text().split()[0].lower()
                )
                ready = args.output / "desktop-passed.json"
                ready.with_suffix(".tmp").write_text(
                    json.dumps(
                        {
                            "sha": args.source_sha,
                            "setup": str(setup),
                            "size": size,
                            "digest": expected,
                        }
                    ),
                    encoding="utf-8",
                )
                ready.with_suffix(".tmp").replace(ready)
                if receipt is None:
                    deadline = time.monotonic() + args.wait_seconds
                    while not args.receipt.is_file():
                        if time.monotonic() >= deadline:
                            raise TimeoutError(
                                "Desktop passed; waiting for the publisher's release receipt timed out"
                            )
                        time.sleep(1)
                    receipt = release_receipt(args)
                    if not any(
                        n.lower().endswith(".exe") and v == [size, expected]
                        for n, v in receipt["assets"].items()
                    ):
                        raise ValueError(
                            "Published installer differs from the one tested"
                        )
            cmd = [
                sys.executable,
                str(Path(__file__).resolve()),
                *sys.argv[1:],
                "--stage",
                name,
            ]
            with exclusive() if name in ("package", "desktop") else nullcontext():
                wait_for_capacity(
                    args.min_commit_mib * MIB, args.wait_seconds, watch_models=False
                )
                print(f"Starting {name}", flush=True)
                attempt = 1
                while (args.output / f"{name}-{attempt}.jsonl").exists():
                    attempt += 1
                results.append(measure(name, cmd, args.output, env, attempt=attempt))
    finally:
        attempts = [
            json.loads(path.read_text(encoding="utf-8"))
            for name in (*STAGES, "compression")
            for path in sorted(args.output.glob(name + "-[0-9]*.json"))
        ]
        summary.write_text(
            json.dumps(
                {
                    "source": args.source_sha,
                    "tag": receipt["tag"] if receipt else None,
                    "passed": len(results) == len(STAGES),
                    "stages": results,
                    "attempts": attempts,
                },
                indent=2,
            ),
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
