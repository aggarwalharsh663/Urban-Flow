# UrbanFlow Model Switcher (v2 corrective audit)
# Preserves ALL unrelated .env keys, comments, and blank lines verbatim.
# Updates/removes ONLY the explicitly managed model configuration keys.
param(
    [Parameter(Mandatory=$true)]
    [ValidateSet("experiment_e", "experiment_d", "coco_default")]
    [string]$Model,

    [ValidateSet("true", "false")]
    [string]$MicroBatch = "true",

    [int]$ImgSz = 832,
    [double]$Conf = 0.325,
    [double]$Iou = 0.70,
    [int]$MaxDet = 300,
    [int]$BatchSize = 4,
    [double]$BatchDelayMs = 8.0,
    [int]$MaxQueue = 64,
    [string]$EnvPath = ""
)

$envFile = if ($EnvPath) { $EnvPath } else { Join-Path $PSScriptRoot ".env" }
$managedKeys = @(
    "URBANFLOW_MODEL_ID",
    "URBANFLOW_IMGSZ",
    "URBANFLOW_CONF",
    "URBANFLOW_IOU",
    "URBANFLOW_MAX_DET",
    "URBANFLOW_MICRO_BATCH",
    "URBANFLOW_MICRO_BATCH_SIZE",
    "URBANFLOW_MICRO_BATCH_DELAY_MS",
    "URBANFLOW_MICRO_BATCH_MAX_QUEUE"
)

$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$existingLines = @()
if (Test-Path $envFile) {
    Copy-Item $envFile "$envFile.bak_$stamp" -Force
    $existingLines = Get-Content -Path $envFile -Encoding UTF8
}

# Build desired managed values
$desired = [ordered]@{}
if ($Model -eq "coco_default") {
    $desired["URBANFLOW_MICRO_BATCH"] = "false"
} else {
    $desired["URBANFLOW_MODEL_ID"] = $Model
    $desired["URBANFLOW_IMGSZ"] = "$ImgSz"
    $desired["URBANFLOW_CONF"] = "$Conf"
    $desired["URBANFLOW_IOU"] = "$Iou"
    $desired["URBANFLOW_MAX_DET"] = "$MaxDet"
    $desired["URBANFLOW_MICRO_BATCH"] = $MicroBatch
    $desired["URBANFLOW_MICRO_BATCH_SIZE"] = "$BatchSize"
    $desired["URBANFLOW_MICRO_BATCH_DELAY_MS"] = "$BatchDelayMs"
    $desired["URBANFLOW_MICRO_BATCH_MAX_QUEUE"] = "$MaxQueue"
}

$seenKeys = @{}
$outLines = New-Object System.Collections.Generic.List[string]

foreach ($line in $existingLines) {
    if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=') {
        $key = $matches[1]
        if ($managedKeys -contains $key) {
            if ($desired.Contains($key)) {
                $outLines.Add("$key=$($desired[$key])")
                $seenKeys[$key] = $true
            }
            # If key is managed and NOT in $desired (e.g. coco_default), remove it cleanly
            continue
        }
    }
    $outLines.Add($line)
}

# Append any desired managed keys not already present
foreach ($key in $desired.Keys) {
    if (-not $seenKeys.ContainsKey($key)) {
        $outLines.Add("$key=$($desired[$key])")
    }
}

Set-Content -Path $envFile -Value $outLines -Encoding UTF8
Write-Host "Updated $envFile safely (preserved unrelated keys) -> Model=$Model, MicroBatch=$($desired['URBANFLOW_MICRO_BATCH'])"
Write-Host "Restart the UrbanFlow backend to apply."
