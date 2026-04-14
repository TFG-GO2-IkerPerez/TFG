param(
    [string]$Repository = "TFG-GO2-IkerPerez/TFG",
    [string[]]$Branches = @("main", "integration"),
    [switch]$Apply
)

$ErrorActionPreference = "Stop"

function Resolve-GhCli {
    $command = Get-Command gh -ErrorAction SilentlyContinue
    if ($command) {
        return $command.Source
    }

    $candidates = @(
        "C:\Program Files\GitHub CLI\gh.exe",
        (Join-Path $env:LOCALAPPDATA "Programs\GitHub CLI\gh.exe")
    )

    foreach ($candidate in $candidates) {
        if (Test-Path $candidate) {
            return $candidate
        }
    }

    throw "GitHub CLI 'gh' no esta disponible. Instalalo o anadelo al PATH antes de continuar."
}

$ghCli = Resolve-GhCli

& $ghCli auth status *> $null
if ($LASTEXITCODE -ne 0) {
    throw "GitHub CLI esta instalado pero no autenticado. Ejecuta 'gh auth login' y repite."
}

function Invoke-Gh {
    param([string[]]$GhArgs)

    Write-Host "+ $ghCli $($GhArgs -join ' ')"
    if ($Apply) {
        & $ghCli @GhArgs
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }
    }
}

Write-Host "Configuracion objetivo para $Repository"
if ($Apply) {
    Write-Host "Modo apply."
}
else {
    Write-Host "Modo dry-run. Usa -Apply para ejecutar cambios reales."
}

Invoke-Gh -GhArgs @(
    "repo", "edit", $Repository,
    "--enable-issues=true",
    "--enable-projects=true",
    "--enable-wiki=false",
    "--delete-branch-on-merge=true",
    "--enable-auto-merge=false",
    "--enable-merge-commit=false",
    "--enable-rebase-merge=false",
    "--enable-squash-merge=true"
)

$labels = @(
    @{ Name = "bug"; Color = "d73a4a"; Description = "Fallo reproducible" },
    @{ Name = "feature"; Color = "a2eeef"; Description = "Nueva funcionalidad o contrato" },
    @{ Name = "chore"; Color = "cfd3d7"; Description = "Mantenimiento tecnico" },
    @{ Name = "docker"; Color = "0e8a16"; Description = "Docker, Compose o GHCR" },
    @{ Name = "ros2"; Color = "1d76db"; Description = "ROS 2, interfaces o nodos" },
    @{ Name = "docs"; Color = "0075ca"; Description = "Documentacion" },
    @{ Name = "blocked"; Color = "b60205"; Description = "Bloqueado por accion externa" }
)

foreach ($label in $labels) {
    Invoke-Gh -GhArgs @(
        "label", "create", $label.Name,
        "--repo", $Repository,
        "--color", $label.Color,
        "--description", $label.Description,
        "--force"
    )
}

foreach ($branch in $Branches) {
    $body = @{
        required_status_checks        = @{
            strict   = $true
            contexts = @("validate")
        }
        enforce_admins                = $true
        required_pull_request_reviews = @{
            dismiss_stale_reviews           = $true
            require_code_owner_reviews      = $false
            required_approving_review_count = 0
        }
        restrictions                   = $null
        required_linear_history        = $false
        allow_force_pushes             = $false
        allow_deletions                = $false
    } | ConvertTo-Json -Depth 8

    $tmp = New-TemporaryFile
    try {
        $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
        [System.IO.File]::WriteAllText($tmp, $body, $utf8NoBom)
        Invoke-Gh -GhArgs @(
            "api",
            "--method", "PUT",
            "-H", "Accept: application/vnd.github+json",
            "/repos/$Repository/branches/$branch/protection",
            "--input", $tmp
        )
    }
    finally {
        Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
    }
}
