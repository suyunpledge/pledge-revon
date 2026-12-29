"""Build only the locked Sagix host, with Microsoft's fixed x64 renderer. No user profile."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
from urllib.request import urlopen
import zipfile


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def stage(source, destination, cache):
    lock = json.loads(Path(__file__).with_name("sagix.lock.json").read_text("utf8"))
    destination.mkdir(parents=True, exist_ok=False)
    for name, expected in lock["files"].items():
        path = (source / name).resolve(strict=True)
        if not path.is_relative_to(source) or not (destination / name).resolve().is_relative_to(destination):
            raise ValueError(f"Invalid Sagix input: {name}")
        data = path.read_bytes()
        if path.suffix in (".py", ".html", ".css", ".js", ".cs", ".ps1", ".svg", ".json"):
            data = data.replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Unexpected Sagix source: {name}")
        target = destination / name
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(data)

    # Compile outside the checkout. The locked build script verifies the NuGet package
    # before extracting or compiling anything. Copy only the required bridge files.
    with tempfile.TemporaryDirectory() as staging:
        build = Path(staging)
        for name in ("edge", "ui"):
            shutil.copytree(destination / name, build / name)
        # Sagix correctly strips WEBVIEW2_* overrides before starting the bridge.
        # Bind the verified bridge directly to its sibling runtime at compile time.
        host = build / "edge/GoogleView.cs"
        original = host.read_text("utf8")
        anchor = "CoreWebView2Environment.CreateAsync(null, folder, opts)"
        if original.count(anchor) != 1:
            raise ValueError("Review the Sagix WebView2 host before updating it")
        fixed = ('System.IO.Path.GetFullPath(System.IO.Path.Combine('
                 'System.AppDomain.CurrentDomain.BaseDirectory, "..", "..", "webview2"))')
        host.write_text(original.replace(anchor, anchor.replace("null", fixed)), "utf8")
        output = build / "build/edge"
        output.mkdir(parents=True)
        sdk = output / "sdk.nupkg"
        for path in (cache / "sagix-sdk.nupkg", source / "build/edge/sdk.nupkg"):
            if path.is_file():
                if digest(path) != lock["sdk_sha256"]:
                    raise ValueError("Unexpected WebView2 SDK")
                shutil.copyfile(path, sdk)
                break
        # Do not inherit PowerShell 7's incompatible module path in Windows PowerShell 5.
        powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
        subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                        "Bypass", "-File", str(build / "edge/build.ps1")], env=env, check=True)
        bridge = destination / "build/edge"
        bridge.mkdir(parents=True)
        executable = lock.get("bridge", "SagixWebView.exe")
        if Path(executable).name != executable or not executable.endswith(".exe"):
            raise ValueError("Invalid Sagix bridge filename")
        if executable not in (destination / "edge_search.py").read_text("utf8"):
            raise ValueError("Sagix bridge name and Python host disagree")
        for name in ("SagixWebView.exe", "Microsoft.Web.WebView2.Core.dll",
                     "Microsoft.Web.WebView2.WinForms.dll", "WebView2Loader.dll", "tabs-v2"):
            target = executable if name == "SagixWebView.exe" else name
            shutil.copyfile(output / name, bridge / target)
        with zipfile.ZipFile(sdk) as archive:
            for name in ("LICENSE.txt", "NOTICE.txt"):
                (bridge / name).write_bytes(archive.read(name))

    schemas = runpy.run_path(str(destination / "sagix_mcp.py"))["TOOLS"]
    (destination / "sagix-tools.json").write_text(json.dumps(schemas, ensure_ascii=False), "utf8")
    cache.mkdir(parents=True, exist_ok=True)
    cab = cache / lock["fixed_url"].split("/")[-1]
    if not cab.exists():
        with tempfile.TemporaryDirectory(dir=cache) as temp:
            part = Path(temp) / cab.name
            with urlopen(lock["fixed_url"], timeout=120) as response, part.open("wb") as stream:
                shutil.copyfileobj(response, stream)
            if digest(part) != lock["fixed_sha256"]:
                raise ValueError("Unexpected WebView2 download")
            part.replace(cab)
    if digest(cab) != lock["fixed_sha256"]:
        raise ValueError("Unexpected WebView2 fixed runtime in cache")
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        subprocess.run(["expand.exe", "-F:*", str(cab), temp], stdout=subprocess.DEVNULL, check=True)
        engine = Path(temp) / cab.stem
        if not (engine / "msedgewebview2.exe").is_file():
            raise ValueError("Missing WebView2 renderer")
        engine.rename(destination / "webview2")
    print("Sagix", lock["version"], cab.stem)


if __name__ == "__main__":
    stage(*(Path(arg).resolve() for arg in sys.argv[1:]))
