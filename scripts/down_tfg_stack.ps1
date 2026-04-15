$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $repoRoot "compose\compose.yaml"
$composeProfiles = @("dev", "voice", "sim", "hw", "release", "hw-release", "asr-whisper", "asr-vosk")

$command = @("docker", "compose", "-f", $composeFile)
foreach ($profile in $composeProfiles) {
    $command += @("--profile", $profile)
}
$command += @("down", "--remove-orphans")

$argumentString = (
    $command[1..($command.Length - 1)] | ForEach-Object {
        if ($_ -match '[\s"]') {
            '"' + $_.Replace('"', '\"') + '"'
        }
        else {
            $_
        }
    }
) -join ' '

$output = & cmd /d /c "$($command[0]) $argumentString 2>&1"
$exitCode = $LASTEXITCODE
$message = ($output | Out-String).Trim()

if ($message) {
    Write-Host $message
}

if ($exitCode -ne 0) {
    throw "El teardown del stack TFG fallo con salida ${exitCode}."
}
