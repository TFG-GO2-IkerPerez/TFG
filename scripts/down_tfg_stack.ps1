$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $repoRoot "compose\compose.yaml"
$projectName = "tfg-go2"

function Format-ProcessArgument {
    param([string]$Value)

    if ($Value -notmatch '[\s"]') {
        return $Value
    }

    return '"' + ($Value -replace '"', '\"') + '"'
}

function Invoke-DockerCommand {
    param(
        [string[]]$Arguments,
        [switch]$IgnoreExitCode
    )

    $startInfo = New-Object System.Diagnostics.ProcessStartInfo
    $startInfo.FileName = "docker"
    $startInfo.Arguments = (($Arguments | ForEach-Object { Format-ProcessArgument $_ }) -join " ")
    $startInfo.UseShellExecute = $false
    $startInfo.RedirectStandardOutput = $true
    $startInfo.RedirectStandardError = $true

    $process = New-Object System.Diagnostics.Process
    $process.StartInfo = $startInfo
    [void]$process.Start()

    $stdout = $process.StandardOutput.ReadToEnd()
    $stderr = $process.StandardError.ReadToEnd()
    $process.WaitForExit()

    if ($stdout) {
        Write-Host ($stdout.TrimEnd())
    }

    if ($stderr) {
        Write-Host ($stderr.TrimEnd())
    }

    if (-not $IgnoreExitCode -and $process.ExitCode -ne 0) {
        throw "El teardown del stack TFG fallo con salida $($process.ExitCode)."
    }

    return [pscustomobject]@{
        ExitCode = $process.ExitCode
        StdOut = $stdout.Trim()
        StdErr = $stderr.Trim()
    }
}

[void](Invoke-DockerCommand -Arguments @("compose", "-f", $composeFile, "down", "--remove-orphans"))

$containerIds = (Invoke-DockerCommand -Arguments @("ps", "-aq", "--filter", "label=com.docker.compose.project=$projectName")).StdOut `
    -split '\r?\n' |
    Where-Object { $_ }

if ($containerIds.Count -gt 0) {
    [void](Invoke-DockerCommand -Arguments (@("rm", "-f") + $containerIds))
}

$networkIds = (Invoke-DockerCommand -Arguments @("network", "ls", "-q", "--filter", "label=com.docker.compose.project=$projectName")).StdOut `
    -split '\r?\n' |
    Where-Object { $_ }

if ($networkIds.Count -gt 0) {
    [void](Invoke-DockerCommand -Arguments (@("network", "rm") + $networkIds) -IgnoreExitCode)
}
