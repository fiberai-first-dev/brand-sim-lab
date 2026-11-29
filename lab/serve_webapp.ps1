# Host the FyBud Lab webapp on your LAN for teammates.
# Usage (from lab/):
#   .\serve_webapp.ps1
#   .\serve_webapp.ps1 -Port 8501
# Teammates open: http://<this-machine-LAN-IP>:8501

param(
    [int]$Port = 8501,
    [string]$Address = "0.0.0.0"
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".\.venv\Scripts\Activate.ps1")) {
    Write-Host "No .venv found. Create one first:" -ForegroundColor Yellow
    Write-Host "  py -3 -m venv .venv"
    Write-Host "  .\.venv\Scripts\Activate.ps1"
    Write-Host "  python -m pip install -r requirements.txt"
    exit 1
}

.\.venv\Scripts\Activate.ps1

# Best-effort LAN IP hint
try {
    $ip = (Get-NetIPAddress -AddressFamily IPv4 |
        Where-Object { $_.IPAddress -notlike "127.*" -and $_.PrefixOrigin -ne "WellKnown" } |
        Select-Object -First 1 -ExpandProperty IPAddress)
} catch {
    $ip = $null
}

Write-Host ""
Write-Host "FyBud Lab webapp" -ForegroundColor Cyan
Write-Host "  Binding:  http://${Address}:${Port}"
if ($ip) {
    Write-Host "  Team URL: http://${ip}:${Port}" -ForegroundColor Green
} else {
    Write-Host "  Team URL: http://<your-LAN-IP>:${Port}" -ForegroundColor Green
}
Write-Host "  Keep this window open while the team uses the lab."
Write-Host "  Ctrl+C to stop."
Write-Host ""

# Optional: open firewall rule (may require admin — ignore failures)
try {
    $rule = "FyBud Lab Webapp $Port"
    if (-not (Get-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue)) {
        New-NetFirewallRule -DisplayName $rule -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow -Profile Private,Domain -ErrorAction SilentlyContinue | Out-Null
    }
} catch { }

streamlit run webapp/Home.py `
    --server.address $Address `
    --server.port $Port `
    --server.headless true `
    --browser.gatherUsageStats false
