<#
.SYNOPSIS
    Build the Revon Windows installer (Revon-Setup-<version>.exe).

.DESCRIPTION
    1. PyInstaller builds the runtime: Revon.exe + revon-python.exe sharing one folder
       (PySide6, QtWebEngine and the other wheels).
    2. The app's source is copied beside them into Revon\app (it runs from source).
    3. A smoke run of the frozen runtime checks that the kernel and GUI import.
    4. Inno Setup packs everything into one per-user installer.

    Needs: a bootstrap Python (.venv\qt, see install-qt.ps1) and Inno Setup (7 for the x64 installer).
    The default build provisions a private, version-locked Qt build environment.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File revon-gui\desktop\installer\build-installer.ps1
#>
param(
    [string]$PythonExe = '',
    [string]$Iscc = '',
    [string]$RuntimeCache = '',
    [string]$SagixSource = $env:REVON_SAGIX_SOURCE,
    [switch]$SkipPyInstaller,
    [switch]$StageOnly,
    [string]$ArtifactDirectory = '',
    [string]$SourceRoot = '',
    [string]$CompressionMonitorPython = ''
)
$ErrorActionPreference = 'Stop'
$here = if ($SourceRoot) { Join-Path ([IO.Path]::GetFullPath($SourceRoot)) 'revon-gui/desktop/installer' } else { $PSScriptRoot }
$gui = Split-Path -Parent (Split-Path -Parent $here)
$root = Split-Path -Parent $gui
$artifactRoot = if ($ArtifactDirectory) { [IO.Path]::GetFullPath($ArtifactDirectory) } else { $here }
$work = Join-Path $artifactRoot 'build'
$dist = Join-Path $artifactRoot 'dist'
$out = Join-Path $artifactRoot 'output'
$bundle = Join-Path $dist 'Revon'
$runtimeScript = Join-Path $root 'scripts/prepare_pack_runtimes.py'
$runtimeLock = Get-Content -LiteralPath (Join-Path $here 'runtimes.lock.json') -Raw | ConvertFrom-Json
if (-not $SagixSource) { $SagixSource = Join-Path (Split-Path -Parent $root) 'Sulan' }
if (-not (Test-Path -LiteralPath (Join-Path $SagixSource 'revon_host.py'))) {
    throw 'Pass -SagixSource pointing to the pinned Sagix sources or an installed Revon app\sagix directory.'
}
if (-not $RuntimeCache) { $RuntimeCache = Join-Path $work 'downloads' }
$explicitPython = [bool]$PythonExe

if (-not $PythonExe) {
    $PythonExe = Join-Path $root '.venv\qt\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $PythonExe)) {
        # A worktree has no .venv of its own: use the main checkout's.
        $common = (& git -C $root rev-parse --path-format=absolute --git-common-dir).Trim()
        $PythonExe = Join-Path (Split-Path -Parent $common) '.venv\qt\Scripts\python.exe'
    }
}
if (-not (Test-Path -LiteralPath $PythonExe)) { throw "Qt Python not found: $PythonExe (run install-qt.ps1)" }
if (-not $Iscc) {
    $candidates = foreach ($major in 7, 6) {
        foreach ($location in "$env:LOCALAPPDATA\Programs", $env:ProgramFiles, ${env:ProgramFiles(x86)}) {
            Join-Path $location "Inno Setup $major\ISCC.exe"
        }
    }
    $Iscc = $candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
}
if (-not $Iscc) { throw 'Inno Setup (ISCC.exe) not found. Install Inno Setup 7 or pass -Iscc.' }

$version = (Select-String -LiteralPath (Join-Path $root 'pyproject.toml') -Pattern '^version\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
$commit = (& git -C $root rev-parse --short HEAD).Trim()
Write-Output "Revon $version ($commit)"

# 1. Frozen runtime
if (-not $SkipPyInstaller) {
    $versionProbe = 'import platform; print(platform.python_version())'
    if ((& $PythonExe -c $versionProbe) -ne $runtimeLock.desktop_python.version) {
        if ($explicitPython) { throw "-PythonExe must use desktop CPython $($runtimeLock.desktop_python.version)." }
        $hostDir = Join-Path $work 'hosts'
        $buildHost = & $PythonExe $runtimeScript $hostDir --cache $RuntimeCache --build-host
        if ($LASTEXITCODE -ne 0) { throw 'Could not prepare the pinned build host.' }
        $qtDir = Join-Path $hostDir "qt-$($runtimeLock.desktop_python.version)"
        $PythonExe = Join-Path $qtDir 'Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $PythonExe)) {
            & $buildHost -m venv $qtDir
            if ($LASTEXITCODE -ne 0) { throw 'Could not create the Qt build environment.' }
        }
        & $PythonExe -m pip install -r (Join-Path $gui 'requirements-qt.txt') 'PyInstaller==6.22.3'
        if ($LASTEXITCODE -ne 0) { throw 'Could not install the Qt build dependencies.' }
    }
    & $PythonExe -m PyInstaller --noconfirm --log-level WARN --distpath $dist --workpath $work (Join-Path $here 'revon.spec')
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }
}

# 2. App source, as plain files (no tests, caches or build output)
& $PythonExe $runtimeScript (Join-Path $bundle 'runtimes') --cache $RuntimeCache
if ($LASTEXITCODE -ne 0) { throw 'Private plugin runtime staging failed.' }
$app = Join-Path $bundle 'app'
if (Test-Path -LiteralPath $app) { Remove-Item -LiteralPath $app -Recurse -Force }
$excludeDirs = @('__pycache__', '.pytest_cache', 'tests', 'build', 'dist', 'build-source', 'output', 'node_modules', 'installer')
$excludeFiles = @('test_*.py', '*_test.py', 'conftest.py', '*.pyc', '.openclaw-tmp*', '*.spec', '.secret_store.json', '*-desktop.json', '*-diagnose.json')
foreach ($part in @('revon', 'revon-gui', 'bundles', 'templates')) {
    $source = Join-Path $root $part
    if (-not (Test-Path -LiteralPath $source)) { continue }
    & robocopy $source (Join-Path $app $part) /E /NFL /NDL /NJH /NJS /NP /XD @excludeDirs /XF @excludeFiles | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Copying $part failed ($LASTEXITCODE)." }
}
foreach ($file in @('run.py', 'pyproject.toml', 'LICENSE', 'README.md', 'README.zh.md')) {
    Copy-Item -LiteralPath (Join-Path $root $file) -Destination $app
}
Set-Content -LiteralPath (Join-Path $app 'BUILD.txt') -Value "Revon $version`ncommit $commit`nbuilt $(Get-Date -Format s)" -Encoding UTF8
& $PythonExe -B (Join-Path $here 'stage_sagix.py') $SagixSource (Join-Path $app 'sagix') $RuntimeCache
if ($LASTEXITCODE -ne 0) { throw 'Sagix browser staging failed.' }

# 3. Smoke: the frozen runtime must import the kernel and the GUI from app\
# Native stderr must not abort the script; the output is checked instead.
# (Windows PowerShell strips embedded double quotes from native arguments: use single quotes.)
$ErrorActionPreference = 'Continue'
$probe = "import revon, revon.cli, qt_frontend.app, qt_frontend.service_host, PySide6.QtWebEngineQuick; print('imports-ok')"
$result = & (Join-Path $bundle 'revon-python.exe') -c $probe 2>&1 | Out-String
if ($LASTEXITCODE -ne 0 -or $result -notmatch 'imports-ok') { throw "Frozen runtime smoke failed:`n$result" }
$result = & (Join-Path $bundle 'revon-python.exe') (Join-Path $root 'verify/installer_sagix.py') 2>&1 | Out-String
if ($LASTEXITCODE -ne 0 -or $result -notmatch 'sagix-bundle-ok') { throw "Bundled browser smoke failed:`n$result" }
Write-Output $result.Trim()
$result = & (Join-Path $bundle 'revon-python.exe') (Join-Path $root 'verify/installer_runtimes.py') 2>&1 | Out-String
if ($LASTEXITCODE -ne 0 -or $result -notmatch 'runtime-bundle-ok') { throw "Bundled runtime smoke failed:`n$result" }
Write-Output $result.Trim()
$selftest = & (Join-Path $bundle 'revon-python.exe') (Join-Path $app 'run.py') selftest 2>&1 | Select-Object -Last 1
$ErrorActionPreference = 'Stop'
Write-Output "Frozen selftest: $selftest"
if ($LASTEXITCODE -ne 0 -or $selftest -notmatch '^\s*(\d+)/\1 checks passed\s*$') { throw 'Frozen selftest did not pass.' }

# 4. Installer
if ($StageOnly) { return }
$integration = Get-Content -LiteralPath (Join-Path (Split-Path -Parent $here) 'install-shell-integration.ps1') -Raw
$block = [regex]::Match($integration, '\$Extensions = @\(([\s\S]*?)\)').Groups[1].Value
$extensions = [regex]::Matches($block, "'(\.[^']+)'") | ForEach-Object { $_.Groups[1].Value }
$lines = foreach ($ext in $extensions) {
    "Root: HKCU; Subkey: ""Software\Classes\Applications\Revon.exe\SupportedTypes""; ValueType: string; ValueName: ""$ext""; ValueData: """"; Tasks: openwith"
    "Root: HKCU; Subkey: ""Software\Classes\$ext\OpenWithList\Revon.exe""; Flags: uninsdeletekey; Tasks: openwith"
}
Set-Content -LiteralPath (Join-Path $here 'openwith.iss') -Value $lines -Encoding UTF8
[IO.Directory]::CreateDirectory($out) | Out-Null
$compilerArgs = @('/Q', "/DAppVersion=$version", "/DDistDir=$bundle", "/DOutputDir=$out", (Join-Path $here 'revon.iss'))
if ($CompressionMonitorPython) {
    $monitor = Join-Path $PSScriptRoot '../../../verify/windows_release_memory.py'
    & $CompressionMonitorPython $monitor $Iscc @compilerArgs
} else {
    & $Iscc @compilerArgs
}
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup failed.' }
$setup = Join-Path $out "Revon-Setup-$version.exe"
$sha256 = [Security.Cryptography.SHA256]::Create()
$stream = [IO.File]::OpenRead($setup)
try {
    $hash = [BitConverter]::ToString($sha256.ComputeHash($stream)).Replace('-', '')
} finally {
    $stream.Dispose()
    $sha256.Dispose()
}
Set-Content -LiteralPath "$setup.sha256" -Value "$hash  Revon-Setup-$version.exe" -Encoding ASCII
Write-Output ("Installer: {0} ({1:N0} MB)" -f $setup, ((Get-Item -LiteralPath $setup).Length / 1MB))
Write-Output "SHA256: $hash"
