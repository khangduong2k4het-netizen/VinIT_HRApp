# Cài đặt HRA trên Windows bằng một lệnh. Chạy lại an toàn (dùng lại venv, node_modules, .env có sẵn).
#
#   .\setup.ps1                  cài đặt, hỏi chọn PostgreSQL trên máy hoặc Supabase
#   .\setup.ps1 -Reinstall       cài lại thư viện Python và Node từ đầu
#   .\setup.ps1 --mode supabase  các tham số khác được chuyển cho backend/scripts/setup_env.py
#
# Nếu PowerShell chặn script: powershell -ExecutionPolicy Bypass -File .\setup.ps1
[CmdletBinding()]
param(
    [switch]$Reinstall,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$SetupArgs
)

$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'
Set-Location -LiteralPath $PSScriptRoot

function Write-Step([string]$Message) { Write-Host "`n==> $Message" -ForegroundColor Cyan }
function Write-Ok([string]$Message) { Write-Host "  [OK] $Message" -ForegroundColor Green }
function Write-Warn([string]$Message) { Write-Host "  [!] $Message" -ForegroundColor Yellow }
function Stop-Setup([string]$Message) {
    Write-Host "`nLỖI: $Message" -ForegroundColor Red
    exit 1
}

# ---------------------------------------------------------------- 1. Kiểm tra phần mềm cần có
Write-Step 'Kiểm tra phần mềm cần có'

$python = $null
foreach ($candidate in @('py -3.13', 'py -3.12', 'py -3.11', 'python', 'python3')) {
    $parts = $candidate.Split(' ')
    if (-not (Get-Command $parts[0] -ErrorAction SilentlyContinue)) { continue }
    $extra = @($parts | Select-Object -Skip 1)
    $check = & $parts[0] @extra -c 'import sys; print(1 if sys.version_info >= (3, 11) else 0)' 2>$null
    if ($LASTEXITCODE -eq 0 -and "$check".Trim() -eq '1') { $python = $parts; break }
}
if (-not $python) {
    Stop-Setup 'Cần Python 3.11 trở lên. Tải tại https://www.python.org/downloads/ (tick "Add python.exe to PATH"), rồi mở lại PowerShell.'
}
$pyExtra = @($python | Select-Object -Skip 1)
$pyVersion = & $python[0] @pyExtra -c 'import platform; print(platform.python_version())'
Write-Ok "Python $pyVersion"

if (-not (Get-Command node -ErrorAction SilentlyContinue) -or -not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Stop-Setup 'Cần Node.js 20 trở lên (kèm npm). Tải bản LTS tại https://nodejs.org/, rồi mở lại PowerShell.'
}
$nodeVersion = (& node -v).Trim()
if ([int]($nodeVersion.TrimStart('v').Split('.')[0]) -lt 20) {
    Stop-Setup "Node.js $nodeVersion quá cũ; cần 20 trở lên (https://nodejs.org/)."
}
Write-Ok "Node.js $nodeVersion"

if ((Get-Command tesseract -ErrorAction SilentlyContinue) -or (Test-Path 'C:\Program Files\Tesseract-OCR\tesseract.exe')) {
    Write-Ok 'Tesseract OCR (đọc CV dạng ảnh/scan)'
} else {
    Write-Warn 'Chưa có Tesseract OCR: vẫn chạy được, nhưng CV dạng ảnh/PDF scan sẽ chuyển "Cần HR kiểm tra". Cài tại https://github.com/UB-Mannheim/tesseract/wiki'
}

# ---------------------------------------------------------------- 2. Backend
Write-Step 'Cài thư viện backend (Python)'
$venvPython = Join-Path $PSScriptRoot 'backend\.venv\Scripts\python.exe'
if ($Reinstall -and (Test-Path 'backend\.venv')) { Remove-Item -Recurse -Force 'backend\.venv' }
if (-not (Test-Path $venvPython)) {
    & $python[0] @pyExtra -m venv backend\.venv
    if ($LASTEXITCODE -ne 0) { Stop-Setup 'Không tạo được môi trường ảo backend\.venv.' }
}
& $venvPython -m pip install --quiet --disable-pip-version-check --upgrade pip
& $venvPython -m pip install --quiet --disable-pip-version-check -e '.\backend[dev]'
if ($LASTEXITCODE -ne 0) { Stop-Setup 'Cài thư viện Python thất bại (xem lỗi ở trên).' }
Write-Ok 'Đã cài backend'

# ---------------------------------------------------------------- 3. Cấu hình + database
Write-Step 'Cấu hình và database'
& $venvPython backend\scripts\setup_env.py @SetupArgs
$configCode = $LASTEXITCODE
if ($configCode -ne 0 -and -not (Test-Path 'backend\.env')) {
    Stop-Setup 'Chưa cấu hình xong database (xem lỗi ở trên). Sửa rồi chạy lại .\setup.ps1'
}

# ---------------------------------------------------------------- 4. Frontend
Write-Step 'Cài thư viện frontend (Node.js)'
if ($Reinstall -and (Test-Path 'frontend\node_modules')) { Remove-Item -Recurse -Force 'frontend\node_modules' }
if (-not (Test-Path 'frontend\node_modules\next')) {
    & npm --prefix frontend ci --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { Stop-Setup 'npm ci thất bại (xem lỗi ở trên).' }
    Write-Ok 'Đã cài frontend'
} else {
    Write-Ok 'Đã có frontend\node_modules (dùng -Reinstall để cài lại)'
}

# ---------------------------------------------------------------- 5. Xong
Write-Host ''
if ($configCode -ne 0) {
    Write-Warn 'Cài đặt xong nhưng bước kiểm tra database còn vấn đề (xem các dòng [!] ở trên).'
} else {
    Write-Host 'Cài đặt xong.' -ForegroundColor Green
}
Write-Host @'

Bước tiếp theo:
  1. Chạy:  .\start.ps1
  2. Mở http://localhost:3000/bootstrap, nhập ADMIN_BOOTSTRAP_TOKEN trong backend\.env để tạo Admin đầu tiên,
     rồi xóa dòng đó khỏi backend\.env.
  Hướng dẫn đầy đủ: LOCAL_DEV.md
'@
exit $configCode
