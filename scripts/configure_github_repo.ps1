param(
    [string]$Repository = "TFG-GO2-IkerPerez/TFG",
    [string[]]$Branches = @("main", "integration"),
    [switch]$Apply
)

$ErrorActionPreference = "Stop"

function Invoke-Gh {
    param([string[]]$Args)

    Write-Host "+ gh $($Args -join ' ')"
    if ($Apply) {
        & gh @Args
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }
    }
}

if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
    throw "GitHub CLI 'gh' no esta instalado. Instala GitHub CLI y ejecuta gh auth login."
}

Write-Host "Configuracion objetivo para $Repository"
Write-Host "Modo dry-run. Usa -Apply para ejecutar cambios reales."

Invoke-Gh @(
    "repo", "edit", $Repository,
    "--enable-issues=true",
    "--enable-projects=true",
    "--enable-wiki=false",
    "--delete-branch-on-merge=true",
    "--enable-auto-merge=false",
    "--allow-merge-commit=false",
    "--allow-rebase-merge=false",
    "--allow-squash-merge=true"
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
    Invoke-Gh @(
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
            required_approving_review_count = 1
        }
        restrictions                   = $null
        required_linear_history        = $false
        allow_force_pushes             = $false
        allow_deletions                = $false
    } | ConvertTo-Json -Depth 8

    $tmp = New-TemporaryFile
    try {
        Set-Content -LiteralPath $tmp -Value $body -Encoding UTF8
        Invoke-Gh @(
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
