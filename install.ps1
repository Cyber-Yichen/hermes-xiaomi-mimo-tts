[CmdletBinding()]
param(
    [string]$HermesHome = $(if ($env:HERMES_HOME) { $env:HERMES_HOME } else { Join-Path $HOME '.hermes' }),
    [string]$Voice = 'Chloe',
    [string]$Model = 'mimo-v2.5-tts',
    [string]$FfmpegPath = '',
    [switch]$NoRestart
)

$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$pluginName = 'xiaomi-mimo-tts'
$providerName = 'xiaomi-mimo'
$pluginSource = Join-Path $projectRoot 'plugin'
$pluginTarget = Join-Path $HermesHome "plugins\$pluginName"
$configPath = Join-Path $HermesHome 'config.yaml'
$envPath = Join-Path $HermesHome '.env'
$backupRoot = Join-Path $HermesHome "backups\$pluginName"
$hermesInVenv = Join-Path $HermesHome 'hermes-agent\venv\Scripts\hermes.exe'

if (-not (Test-Path -LiteralPath $pluginSource)) {
    throw "Plugin source not found: $pluginSource"
}
if (Test-Path -LiteralPath $hermesInVenv) {
    $hermes = $hermesInVenv
} else {
    $hermesCommand = Get-Command hermes -ErrorAction SilentlyContinue
    if (-not $hermesCommand) {
        throw 'Hermes CLI was not found. Install Hermes Agent or pass the correct -HermesHome.'
    }
    $hermes = $hermesCommand.Source
}

New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
if (Test-Path -LiteralPath $configPath) {
    Copy-Item -LiteralPath $configPath -Destination (Join-Path $backupRoot "config-$stamp.yaml") -Force
}
if (Test-Path -LiteralPath $pluginTarget) {
    Copy-Item -LiteralPath $pluginTarget -Destination (Join-Path $backupRoot "plugin-$stamp") -Recurse -Force
    Remove-Item -LiteralPath $pluginTarget -Recurse -Force
}
New-Item -ItemType Directory -Path (Split-Path -Parent $pluginTarget) -Force | Out-Null
Copy-Item -LiteralPath $pluginSource -Destination $pluginTarget -Recurse -Force

function Set-DotEnvValue {
    param([string]$Path, [string]$Name, [string]$Value)
    $lines = [System.Collections.Generic.List[string]]::new()
    if (Test-Path -LiteralPath $Path) {
        foreach ($line in Get-Content -LiteralPath $Path -Encoding UTF8) {
            $lines.Add([string]$line)
        }
    }
    $updated = $false
    for ($index = 0; $index -lt $lines.Count; $index++) {
        if ($lines[$index] -match "^\s*$([regex]::Escape($Name))=") {
            $lines[$index] = "$Name=$Value"
            $updated = $true
            break
        }
    }
    if (-not $updated) {
        $lines.Add("$Name=$Value")
    }
    [System.IO.File]::WriteAllLines($Path, $lines, [System.Text.UTF8Encoding]::new($false))
}

if ($FfmpegPath) {
    $resolvedFfmpeg = (Resolve-Path -LiteralPath $FfmpegPath).Path
} else {
    $ffmpegCommand = Get-Command ffmpeg -ErrorAction SilentlyContinue
    $resolvedFfmpeg = if ($ffmpegCommand) { $ffmpegCommand.Source } else { '' }
}
if ($resolvedFfmpeg) {
    $managedBin = Join-Path $HermesHome 'bin'
    $managedFfmpeg = Join-Path $managedBin 'ffmpeg.exe'
    New-Item -ItemType Directory -Path $managedBin -Force | Out-Null
    if ($resolvedFfmpeg -ne $managedFfmpeg) {
        Copy-Item -LiteralPath $resolvedFfmpeg -Destination $managedFfmpeg -Force
    }
    Set-DotEnvValue -Path $envPath -Name 'MIMO_TTS_FFMPEG' -Value $managedFfmpeg
    Write-Output "ffmpeg=$managedFfmpeg"
} else {
    Write-Warning 'ffmpeg was not found. TTS will work, but Feishu/Lark receives an audio attachment instead of an OGG/Opus voice bubble.'
}

$credentialNames = @(
    'MIMO_TTS_API_KEY',
    'XIAOMI_TOKEN_PLAN_API_KEY',
    'XIAOMI_API_KEY'
)
$hasCredential = $false
if (Test-Path -LiteralPath $envPath) {
    $envLines = Get-Content -LiteralPath $envPath -Encoding UTF8
    foreach ($name in $credentialNames) {
        if ($envLines -match "^\s*$([regex]::Escape($name))=\S+") {
            $hasCredential = $true
            break
        }
    }
}
if (-not $hasCredential) {
    Write-Warning "No MiMo API key was found in $envPath. Add one of: $($credentialNames -join ', ')."
}

$env:HERMES_HOME = $HermesHome
& $hermes plugins enable $pluginName
if ($LASTEXITCODE -ne 0) {
    throw "Could not enable plugin: $pluginName"
}
foreach ($setting in @(
    @('tts.provider', $providerName),
    @('tts.voice', $Voice),
    @('tts.model', $Model),
    @('tts.output_format', 'ogg')
)) {
    & $hermes config set $setting[0] $setting[1]
    if ($LASTEXITCODE -ne 0) {
        throw "Could not set Hermes config value: $($setting[0])"
    }
}

if (-not $NoRestart) {
    & $hermes gateway restart
    if ($LASTEXITCODE -ne 0) {
        throw 'Hermes Gateway restart failed.'
    }
}

Write-Output "plugin=$pluginTarget"
Write-Output "provider=$providerName"
Write-Output "voice=$Voice"
Write-Output "model=$Model"
