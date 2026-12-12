$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Python environment missing at $python. Create .venv and install Luma/requirements.txt."
}

& $python -m PyInstaller --noconfirm --distpath (Join-Path $root 'dist') --workpath (Join-Path $root 'build/portrait403/installer') (Join-Path $PSScriptRoot 'Luma.spec')
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller exited with code $LASTEXITCODE."
}
Copy-Item -LiteralPath (Join-Path $PSScriptRoot '使用说明.md') -Destination (Join-Path $root 'dist/Luma4.0.3')
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'assets/comparison.html') -Destination (Join-Path $root 'dist/Luma4.0.3/样片室.html')
Write-Output (Join-Path $root 'dist/Luma4.0.3/Luma.exe')
