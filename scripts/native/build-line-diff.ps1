# Maintainer build. The Windows desktop installs the resulting DLL.
param([string]$Cxx = 'g++')
$ErrorActionPreference = 'Stop'
if ((& $Cxx -dumpmachine) -ne 'x86_64-w64-mingw32') { throw 'Use a Windows x64 MinGW-w64 compiler.' }
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
& $Cxx -std=c++17 -O2 -shared -static -s '-Wl,--no-insert-timestamp' (Join-Path $PSScriptRoot 'line_diff.cpp') -o (Join-Path $root 'revon/line-diff-win-x64.dll')
if ($LASTEXITCODE -ne 0) { throw 'Line diff build failed.' }
