# Chạy HRA trên Windows: backend (mặc định cổng 8000, kèm worker xử lý CV) và frontend (mặc định cổng 3000).
# Dừng bằng Ctrl+C (tắt cả hai). Chạy .\setup.ps1 trước lần đầu.
#
#   .\start.ps1                                       cổng mặc định 8000 / 3000
#   .\start.ps1 -BackendPort 8010 -FrontendPort 3010  khi cổng mặc định đang bận
#
# Nếu PowerShell chặn script: powershell -ExecutionPolicy Bypass -File .\start.ps1
param(
    [int]$BackendPort = 8000,
    [int]$FrontendPort = 3000
)

$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = 'utf-8'
Set-Location -LiteralPath $PSScriptRoot

function Stop-Start([string]$Message) {
    Write-Host "LỖI: $Message" -ForegroundColor Red
    exit 1
}
function Test-PortInUse([int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try { $client.Connect('127.0.0.1', $Port); return $true } catch { return $false } finally { $client.Close() }
}

$venvPython = Join-Path $PSScriptRoot 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $venvPython) -or -not (Test-Path 'backend\.env') -or -not (Test-Path 'frontend\node_modules\next')) {
    Stop-Start 'Chưa cài đặt xong. Chạy .\setup.ps1 trước.'
}
foreach ($port in $BackendPort, $FrontendPort) {
    if (Test-PortInUse $port) {
        Stop-Start "Cổng $port đang được chương trình khác dùng. Tắt nó, hoặc chọn cổng khác: .\start.ps1 -BackendPort 8010 -FrontendPort 3010"
    }
}

# OCR: thêm Tesseract vào PATH của phiên này nếu cài ở vị trí mặc định.
$tesseractDir = 'C:\Program Files\Tesseract-OCR'
if (-not (Get-Command tesseract -ErrorAction SilentlyContinue) -and (Test-Path $tesseractDir)) {
    $env:PATH = "$tesseractDir;$env:PATH"
}
# Frontend chuyển /v1 tới backend qua biến này (ưu tiên hơn frontend\.env.local).
$env:API_INTERNAL_URL = "http://127.0.0.1:$BackendPort"

Write-Host "Khởi động backend (http://127.0.0.1:$BackendPort)..." -ForegroundColor Cyan
$backend = Start-Process -FilePath $venvPython -ArgumentList '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', "$BackendPort" `
    -WorkingDirectory (Join-Path $PSScriptRoot 'backend') -NoNewWindow -PassThru

try {
    $ready = $false
    for ($i = 0; $i -lt 60 -and -not $backend.HasExited; $i++) {
        try {
            $r = Invoke-WebRequest -Uri "http://127.0.0.1:$BackendPort/health/ready" -UseBasicParsing -TimeoutSec 2
            if ($r.StatusCode -eq 200) { $ready = $true; break }
        } catch { }
        Start-Sleep -Seconds 1
    }
    if ($backend.HasExited) { Stop-Start 'Backend dừng ngay khi khởi động (xem lỗi ở trên; thường do backend\.env hoặc database).' }
    if (-not $ready) { Write-Host '  [!] Backend chưa báo sẵn sàng (database?). Vẫn mở frontend.' -ForegroundColor Yellow }

    Write-Host ''
    Write-Host "Mở trình duyệt:  http://localhost:$FrontendPort" -ForegroundColor Green
    Write-Host "Lần đầu:         http://localhost:$FrontendPort/bootstrap  (mã trong backend\.env: ADMIN_BOOTSTRAP_TOKEN)"
    Write-Host 'Dừng:            Ctrl+C'
    Write-Host ''

    # Chạy Next.js từ thư mục frontend để Tailwind đọc đúng tailwind.config.js.
    Push-Location (Join-Path $PSScriptRoot 'frontend')
    try { & node node_modules\next\dist\bin\next dev --port $FrontendPort } finally { Pop-Location }
} finally {
    if ($backend -and -not $backend.HasExited) {
        Write-Host "`nDừng backend..." -ForegroundColor Cyan
        Stop-Process -Id $backend.Id -Force -ErrorAction SilentlyContinue
    }
}
