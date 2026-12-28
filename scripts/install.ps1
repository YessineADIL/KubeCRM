param(
  [string]$ClusterName = "crm",
  [string]$DemoPassword = "CrmDemo2026!",
  [string]$GrafanaPassword = "CrmGrafana2026!"
)
$ErrorActionPreference = "Stop"
$env:CLUSTER_NAME = $ClusterName
$env:DEMO_USER_PASSWORD = $DemoPassword
$env:GRAFANA_ADMIN_PASSWORD = $GrafanaPassword
$gitBash = "C:\Program Files\Git\bin\bash.exe"
$bash = if (Test-Path $gitBash) { $gitBash } else { (Get-Command bash -ErrorAction SilentlyContinue).Source }
if (-not $bash) { throw "Git Bash / WSL bash introuvable. Installez Git for Windows ou WSL2." }
$scriptPath = (Resolve-Path "$PSScriptRoot\install.sh").Path -replace '\\','/'
if ($bash -notlike "*Git*") {
  $scriptPath = $scriptPath -replace '^([A-Za-z]):/', { "/mnt/" + $_.Groups[1].Value.ToLower() + "/" }
}
& $bash $scriptPath
