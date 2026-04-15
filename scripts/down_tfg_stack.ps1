$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $repoRoot "compose\compose.yaml"
$composeProfiles = @("dev", "voice", "sim", "hw", "release", "hw-release", "asr-whisper", "asr-vosk")

$command = @("docker", "compose", "-f", $composeFile)
foreach ($profile in $composeProfiles) {
    $command += @("--profile", $profile)
}
$command += @("down", "--remove-orphans")

$stdoutFile = [System.IO.Path]::GetTempFileName()
$stderrFile = [System.IO.Path]::GetTempFileName()

try {
    $process = Start-Process `
        -FilePath $command[0] `
        -ArgumentList $command[1..($command.Length - 1)] `
        -NoNewWindow `
        -Wait `
        -PassThru `
        -RedirectStandardOutput $stdoutFile `
        -RedirectStandardError $stderrFile

    $stdout = ""
    $stderr = ""

    if (Test-Path $stdoutFile) {
        $stdoutContent = Get-Content -Path $stdoutFile -Raw -ErrorAction SilentlyContinue
        if ($null -ne $stdoutContent) {
            $stdout = [string]$stdoutContent
        }
    }

    if (Test-Path $stderrFile) {
        $stderrContent = Get-Content -Path $stderrFile -Raw -ErrorAction SilentlyContinue
        if ($null -ne $stderrContent) {
            $stderr = [string]$stderrContent
        }
    }

    if ($stdout.Trim()) {
        Write-Host $stdout.TrimEnd()
    }

    if ($stderr.Trim()) {
        Write-Host $stderr.TrimEnd()
    }

    if ($process.ExitCode -ne 0) {
        throw "El teardown del stack TFG fallo con salida $($process.ExitCode)."
    }
}
finally {
    Remove-Item -Path $stdoutFile, $stderrFile -Force -ErrorAction SilentlyContinue
}
