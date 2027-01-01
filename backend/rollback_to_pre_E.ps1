# UrbanFlow Instant Rollback Script -> Pre-Experiment-E Backup
param(
    [ValidateSet("experiment_d", "pre_e_backup")]
    [string]$Target = "experiment_d"
)

$backendDir = $PSScriptRoot
$bakDir = "C:\Users\HARSH AGGARWAL\.gemini\antigravity\scratch\backups\urbanflow_pre_E_20270101\backend"

if ($Target -eq "experiment_d") {
    & (Join-Path $backendDir "switch_model.ps1") -Model "experiment_d" -MicroBatch "false" -ImgSz 832 -Conf 0.325
    Write-Host "Rolled back active model to Experiment D (6-class Indian traffic, serialized)."
} else {
    if (-not (Test-Path $bakDir)) {
        throw "Backup directory not found: $bakDir"
    }
    Copy-Item "$bakDir\.env" "$backendDir\.env" -Force -ErrorAction SilentlyContinue
    Copy-Item "$bakDir\main.py" "$backendDir\main.py" -Force
    Copy-Item "$bakDir\ipc_worker.py" "$backendDir\ipc_worker.py" -Force
    Copy-Item "$bakDir\security_config.py" "$backendDir\security_config.py" -Force
    Copy-Item "$bakDir\services\*.py" "$backendDir\services\" -Force
    Write-Host "Restored full pre-Experiment-E backend files and .env from $bakDir."
}
Write-Host "Restart the UrbanFlow backend to complete rollback."
