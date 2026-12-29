# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

$ErrorActionPreference = "Stop"
$ProjectPath = $PSScriptRoot

$Launcher = Join-Path $ProjectPath "start.bat"

if (-not (Test-Path $Launcher)) {
    throw "Could not find start.bat in $ProjectPath."
}

& $Launcher
