$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$failures = New-Object System.Collections.Generic.List[object]
$checked = 0

Get-ChildItem -Path (Join-Path $repoRoot "scripts") -Recurse -Filter *.ps1 -File | ForEach-Object {
    $checked += 1
    $tokens = $null
    $errors = $null
    [System.Management.Automation.Language.Parser]::ParseFile($_.FullName, [ref]$tokens, [ref]$errors) > $null
    if ($errors.Count -gt 0) {
        $failures.Add([pscustomobject]@{
            Path = $_.FullName
            Errors = ($errors | ForEach-Object {
                "line $($_.Extent.StartLineNumber), col $($_.Extent.StartColumnNumber): $($_.Message)"
            }) -join "; "
        })
    }
}

if ($failures.Count -gt 0) {
    Write-Host "[FAIL] Sintaxis PowerShell invalida en $($failures.Count) scripts:" -ForegroundColor Red
    $failures | Format-List
    exit 1
}

Write-Host "[PASS] Parser PowerShell valido $checked scripts ps1."
