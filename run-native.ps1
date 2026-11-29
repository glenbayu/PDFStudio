# Build and run the Rust UI with the existing Python document engine.
param([Parameter(ValueFromRemainingArguments=$true)][string[]]$Files)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$cargo = (Get-Command cargo -ErrorAction SilentlyContinue).Source
if (-not $cargo) {
    $cargo = Join-Path $env:USERPROFILE '.cargo\bin\cargo.exe'
    if (-not (Test-Path $cargo)) { throw 'Rust/Cargo tidak ditemukan. Install Rust stable dan Microsoft C++ Build Tools.' }
}
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw 'Virtual environment tidak ditemukan. Jalankan build.ps1 terlebih dahulu.' }
$env:PDFSTUDIO_ROOT = $root
& $cargo build --manifest-path (Join-Path $root 'native\Cargo.toml')
if ($LASTEXITCODE -ne 0) { throw 'Build frontend Rust gagal.' }
& (Join-Path $root 'native\target\debug\PDFStudio.exe') @Files
exit $LASTEXITCODE
