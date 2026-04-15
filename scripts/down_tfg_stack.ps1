$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $repoRoot "compose\compose.yaml"
$composeProfiles = @("dev", "voice", "sim", "hw", "release", "hw-release", "asr-whisper", "asr-vosk")

$command = @("docker", "compose", "-f", $composeFile)
foreach ($profile in $composeProfiles) {
    $command += @("--profile", $profile)
}
$command += @("down", "--remove-orphans")

$psi = [System.Diagnostics.ProcessStartInfo]::new()
$psi.FileName = $command[0]
$psi.UseShellExecute = $false
$psi.RedirectStandardOutput = $true
$psi.RedirectStandardError = $true
$psi.Arguments = (
    $command[1..($command.Length - 1)] | ForEach-Object {
        if ($_ -match '\s') {
            '"' + $_.Replace('"', '\"') + '"'
        }
        else {
            $_
        }
    }
) -join ' '

$process = [System.Diagnostics.Process]::Start($psi)
if ($null -eq $process) {
    throw "No se pudo iniciar docker compose para bajar el stack TFG."
}

$stdout = $process.StandardOutput.ReadToEnd()
$stderr = $process.StandardError.ReadToEnd()
$process.WaitForExit()

if ($stdout.Trim()) {
    Write-Host $stdout.TrimEnd()
}

if ($stderr.Trim()) {
    Write-Host $stderr.TrimEnd()
}

if ($process.ExitCode -ne 0) {
    throw "El teardown del stack TFG fallo con salida $($process.ExitCode)."
}
