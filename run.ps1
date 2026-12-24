# Chạy bot trên máy này. Dừng bằng Ctrl+C.
Set-Location $PSScriptRoot
$env:PYTHONUTF8 = '1'
if (-not (Test-Path .venv)) {
    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
}
if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
    Write-Host 'Da tao tep .env. Dien BOT_TOKEN, ADMIN_IDS va cach tra tien roi chay lai.'
    exit 1
}
.\.venv\Scripts\python.exe -m mrbot
