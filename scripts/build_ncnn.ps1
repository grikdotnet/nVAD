# Download and build a static, CPU-only NCNN and install it into runtime/ncnn/.
# Windows version of build_ncnn.sh, for Visual Studio (MSVC).
# Usage: powershell -ExecutionPolicy Bypass -File scripts\build_ncnn.ps1 [version]
# The source archive and the intermediate build go to build/ncnn/.
param([string]$Version = "20261020")

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"  # the progress bar slows the download down

$RootDir = Split-Path -Parent $PSScriptRoot
$WorkDir = Join-Path $RootDir "build\ncnn"
$SrcDir = Join-Path $WorkDir "ncnn-$Version"
$Zip = Join-Path $WorkDir "ncnn-$Version.zip"
$BuildDir = Join-Path $WorkDir "build-$Version"
$InstallPrefix = Join-Path $RootDir "runtime\ncnn"
$Url = "https://github.com/Tencent/ncnn/archive/refs/tags/$Version.zip"

function Invoke-CMake {
    & cmake @args
    if ($LASTEXITCODE -ne 0) { throw "cmake failed with exit code $LASTEXITCODE" }
}

if (-not (Get-Command cmake -ErrorAction SilentlyContinue)) {
    throw "cmake is not on PATH"
}

New-Item -ItemType Directory -Force $WorkDir | Out-Null
if (-not (Test-Path $SrcDir)) {
    if (-not (Test-Path $Zip)) {
        Write-Host "[ncnn] Downloading $Url"
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile "$Zip.part"
        Move-Item "$Zip.part" $Zip
    }
    Write-Host "[ncnn] Unzipping $Zip"
    # tar.exe is part of Windows 10 and later; much faster than Expand-Archive.
    & "$env:SystemRoot\System32\tar.exe" -xf $Zip -C $WorkDir
    if ($LASTEXITCODE -ne 0) {
        if (Test-Path $SrcDir) { Remove-Item -Recurse -Force $SrcDir }
        throw "Cannot unzip $Zip"
    }
}

foreach ($dir in $BuildDir, $InstallPrefix) {
    if (Test-Path $dir) { Remove-Item -Recurse -Force $dir }
}

# NCNN_BUILD_WITH_STATIC_CRT: link the C++ runtime statically (/MT), the same
# as nvad.exe does. SSE2 and AVX2 stay on, unlike in build_ncnn.sh: MSVC cannot
# compile NCNN with AVX on and AVX2 off. NCNN selects the code for the CPU at
# run time.
Invoke-CMake -S $SrcDir -B $BuildDir `
    "-DCMAKE_BUILD_TYPE=Release" `
    "-DBUILD_SHARED_LIBS=OFF" `
    "-DNCNN_SHARED_LIB=OFF" `
    "-DNCNN_BUILD_WITH_STATIC_CRT=ON" `
    "-DNCNN_VULKAN=OFF" `
    "-DNCNN_PIXEL=ON" `
    "-DNCNN_BUILD_TOOLS=OFF" `
    "-DNCNN_BUILD_EXAMPLES=OFF" `
    "-DNCNN_BUILD_TESTS=OFF" `
    "-DNCNN_BUILD_BENCHMARK=OFF" `
    "-DNCNN_OPENMP=OFF" `
    "-DNCNN_BENCHMARK=OFF" `
    "-DCMAKE_INSTALL_PREFIX=$InstallPrefix"

Invoke-CMake --build $BuildDir --config Release --parallel
Invoke-CMake --install $BuildDir --config Release

Write-Host "[ncnn] Installed NCNN $Version to $InstallPrefix"
