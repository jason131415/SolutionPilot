# 交付前检查：重建容器 + 验证新代码已部署
# 用法：powershell -ExecutionPolicy Bypass -File ci\preflight.ps1
# Sprint 35A 教训：本地测试通过 ≠ 功能已上线，必须重建容器并验证。

$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

Write-Host "=== 1. 重建容器 ===" -ForegroundColor Cyan
docker-compose up -d --build backend frontend
if ($LASTEXITCODE -ne 0) { Write-Host "FAIL: docker-compose build" -ForegroundColor Red; exit 1 }

Write-Host "=== 2. 等待后端就绪 ===" -ForegroundColor Cyan
$ready = $false
for ($i = 0; $i -lt 30; $i++) {
  try {
    $h = Invoke-RestMethod -Uri "http://localhost:3101/api/v1/health" -TimeoutSec 2
    if ($h.status -eq "ok") { $ready = $true; break }
  } catch { Start-Sleep -Seconds 2 }
}
if (-not $ready) { Write-Host "FAIL: 后端未就绪" -ForegroundColor Red; exit 1 }
Write-Host "  健康检查: $($h | ConvertTo-Json -Compress)"

Write-Host "=== 3. 确认新代码在容器内 ===" -ForegroundColor Cyan
# 检查本次新增的关键文件（按需调整）
$checks = @(
  "/app/app/services/authz.py"
)
foreach ($f in $checks) {
  $r = docker exec solutionpilot-backend ls $f 2>&1
  if ($LASTEXITCODE -ne 0) { Write-Host "FAIL: 容器内缺少 $f" -ForegroundColor Red; exit 1 }
  Write-Host "  OK: $f"
}

Write-Host "=== 交付前检查通过 ===" -ForegroundColor Green
