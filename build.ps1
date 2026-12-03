# Build the Rust frontend and bundle the Python engine into a per-user Windows application.
param([switch]$SkipInstaller)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
Set-Location $root
$version = '2.0.1'

function Invoke-Checked([scriptblock]$Command, [string]$Description) {
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "$Description gagal (exit $LASTEXITCODE)." }
}

Write-Host '== 1/5 Python backend ==' -ForegroundColor Cyan
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    Invoke-Checked { py -3.12 -m venv .venv } 'Pembuatan virtual environment'
}
Invoke-Checked { & $python -m pip install -r requirements.txt } 'Instalasi dependensi Python'
Invoke-Checked { & $python sample\make_demo.py sample\demo.pdf } 'Pembuatan contoh PDF'

Write-Host '== 2/5 Rust frontend ==' -ForegroundColor Cyan
$cargo = (Get-Command cargo -ErrorAction SilentlyContinue).Source
if (-not $cargo) { $cargo = Join-Path $env:USERPROFILE '.cargo\bin\cargo.exe' }
if (-not (Test-Path $cargo)) { throw 'Rust/Cargo tidak ditemukan. Install Rust stable dan Microsoft C++ Build Tools.' }
Invoke-Checked { & $cargo build --release --locked --manifest-path native\Cargo.toml } 'Build frontend Rust'

Write-Host '== 3/5 Bundle hybrid ==' -ForegroundColor Cyan
Invoke-Checked { & $python -m PyInstaller --noconfirm --clean --distpath dist\backend-build --workpath build\backend packaging\PDFStudio.spec } 'Bundle backend Python'
$bundle = Join-Path $root 'dist\PDFStudio'
# Only replace generated application output, never user settings or installed copies.
if (Test-Path $bundle) { Remove-Item $bundle -Recurse -Force }
New-Item -ItemType Directory -Path $bundle | Out-Null
Copy-Item 'native\target\release\PDFStudio.exe' $bundle
Copy-Item 'dist\backend-build\PDFStudioBackend' (Join-Path $bundle 'backend') -Recurse
New-Item -ItemType Directory -Path (Join-Path $bundle 'sample') | Out-Null
Copy-Item 'sample\demo.pdf' (Join-Path $bundle 'sample')
Copy-Item 'LICENSE','THIRD-PARTY.md','README.md' $bundle
Copy-Item 'native\assets\fonts\OFL-*.txt','native\assets\icons\LICENSE-lucide.txt' $bundle
Copy-Item 'native\assets\licenses' (Join-Path $bundle 'licenses') -Recurse
Invoke-Checked {
    tar.exe --exclude='native/target' --exclude='__pycache__' --exclude='*.pyc' -czf (Join-Path $bundle 'source.tar.gz') -C $root app.py backend.py requirements.txt build.ps1 run-native.ps1 README.md LICENSE THIRD-PARTY.md core native packaging installer assets sample tests
} 'Arsip source aplikasi'
Invoke-Checked { & $python packaging\trim.py (Join-Path $bundle 'backend') } 'Perampingan backend'

Write-Host '== 4/5 Self-test paket ==' -ForegroundColor Cyan
$process = Start-Process (Join-Path $bundle 'PDFStudio.exe') -ArgumentList '--selftest' -PassThru -Wait
if ($process.ExitCode -ne 0) {
    $log = Join-Path $env:TEMP 'pdfstudio_selftest.txt'
    if (Test-Path $log) { Get-Content $log }
    throw 'Self-test paket hybrid gagal.'
}

Write-Host '== 5/5 Paket distribusi ==' -ForegroundColor Cyan
if (-not $SkipInstaller) {
    $iscc = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'),
        'C:\Program Files (x86)\Inno Setup 6\ISCC.exe',
        'C:\Program Files\Inno Setup 6\ISCC.exe'
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $iscc) { $iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source }
    if (-not $iscc) { throw 'Inno Setup 6 tidak ditemukan. Install Inno Setup atau gunakan -SkipInstaller untuk paket portable.' }
    Invoke-Checked { & $iscc /Q 'installer\PDFStudio.iss' } 'Build Setup Wizard'
}
$stage = Join-Path $root 'dist\setup-stage'
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Path $stage | Out-Null
try {
    Copy-Item $bundle (Join-Path $stage 'PDFStudio') -Recurse
    Copy-Item 'installer\install.ps1','installer\uninstall.ps1','installer\Install PDF Studio.cmd' $stage
    Copy-Item 'README.md','LICENSE','THIRD-PARTY.md' $stage
    Compress-Archive -Path (Join-Path $stage '*') -DestinationPath "dist\PDFStudio-Setup-$version.zip" -Force
} finally {
    Remove-Item $stage -Recurse -Force
}
Write-Host "Selesai: dist\PDFStudio\PDFStudio.exe dan dist\PDFStudio-Setup-$version.zip" -ForegroundColor Green
