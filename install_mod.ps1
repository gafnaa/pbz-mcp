param(
    [string]$GameDir = "E:\SteamLibrary\steamapps\common\PBZ"
)

$ErrorActionPreference = "Stop"

$SourceMod = Join-Path $PSScriptRoot "ue4ss_mod\PBZMcpBridge"
$ModsDir = Join-Path $GameDir "platform\steam\ue4ss\Mods"
$TargetMod = Join-Path $ModsDir "PBZMcpBridge"

if (-not (Test-Path $ModsDir)) {
    throw "UE4SS Mods directory not found at: $ModsDir"
}

New-Item -ItemType Directory -Force -Path (Join-Path $TargetMod "Scripts") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $TargetMod "ipc") | Out-Null

Copy-Item -Force (Join-Path $SourceMod "enabled.txt") (Join-Path $TargetMod "enabled.txt")
Copy-Item -Force (Join-Path $SourceMod "Scripts\json.lua") (Join-Path $TargetMod "Scripts\json.lua")
Copy-Item -Force (Join-Path $SourceMod "Scripts\main.lua") (Join-Path $TargetMod "Scripts\main.lua")

Write-Host "Installed PBZMcpBridge UE4SS mod to: $TargetMod"
