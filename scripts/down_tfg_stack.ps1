$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $repoRoot "compose\compose.yaml"
$composeProfiles = @("dev", "voice", "sim", "hw", "release", "hw-release", "asr-whisper", "asr-vosk")

$command = @("docker", "compose", "-f", $composeFile)
foreach ($profile in $composeProfiles) {
    $command += @("--profile", $profile)
}
$command += @("down", "--remove-orphans")

& $command[0] $command[1..($command.Length - 1)]
if ($LASTEXITCODE -ne 0) {
    throw "El teardown del stack TFG fallo con salida ${LASTEXITCODE}."
}
