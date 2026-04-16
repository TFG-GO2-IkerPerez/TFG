$ErrorActionPreference = "Stop"

param(
    [Parameter(Mandatory = $true)]
    [string]$UserName,
    [Parameter(Mandatory = $true)]
    [string]$PrimaryHost,
    [string]$LanHost,
    [string]$AliasBase = "tfg-ubuntu",
    [string]$KeyName = "id_ed25519_tfg_ubuntu",
    [switch]$BootstrapWithPassword,
    [string]$BootstrapHost,
    [string]$SshDirectory,
    [string]$ConfigPath
)

function Resolve-ManagedPath {
    param(
        [string]$ExplicitPath,
        [string]$DefaultDirectory,
        [string]$DefaultLeaf
    )

    if ($ExplicitPath) {
        return $ExplicitPath
    }

    return Join-Path $DefaultDirectory $DefaultLeaf
}

function Ensure-SshDirectory {
    param([string]$Path)

    if (-not (Test-Path $Path)) {
        New-Item -ItemType Directory -Force -Path $Path | Out-Null
    }
}

function Ensure-Ed25519Key {
    param(
        [string]$KeyPath,
        [string]$Comment
    )

    if (Test-Path $KeyPath) {
        return
    }

    & ssh-keygen -t ed25519 -f $KeyPath -N "" -C $Comment | Out-Null
}

function Render-SshBlock {
    param(
        [string]$PrimaryAlias,
        [string]$LanAlias,
        [string]$PrimaryHostValue,
        [string]$LanHostValue,
        [string]$RemoteUser,
        [string]$IdentityFile
    )

    @"
Host $PrimaryAlias
  HostName $PrimaryHostValue
  User $RemoteUser
  IdentityFile $IdentityFile
  IdentitiesOnly yes
  ServerAliveInterval 30
  ServerAliveCountMax 3

Host $LanAlias
  HostName $LanHostValue
  User $RemoteUser
  IdentityFile $IdentityFile
  IdentitiesOnly yes
  ServerAliveInterval 30
  ServerAliveCountMax 3
"@
}

function Set-ManagedBlock {
    param(
        [string]$Path,
        [string]$Content
    )

    $start = "# >>> TFG SSH managed block >>>"
    $end = "# <<< TFG SSH managed block <<<"
    $existing = if (Test-Path $Path) { Get-Content -Raw $Path } else { "" }
    $pattern = "(?s)\Q$start\E.*?\Q$end\E"
    $block = "$start`r`n$Content`r`n$end`r`n"

    if ($existing -match $pattern) {
        $updated = [System.Text.RegularExpressions.Regex]::Replace($existing, $pattern, [System.Text.RegularExpressions.MatchEvaluator]{ param($m) $block })
    }
    elseif ([string]::IsNullOrWhiteSpace($existing)) {
        $updated = $block
    }
    else {
        $updated = $existing.TrimEnd() + "`r`n`r`n" + $block
    }

    Set-Content -Path $Path -Value $updated -Encoding utf8
}

$sshDir = Resolve-ManagedPath -ExplicitPath $SshDirectory -DefaultDirectory (Join-Path $HOME ".ssh") -DefaultLeaf ""
Ensure-SshDirectory -Path $sshDir

$configFile = Resolve-ManagedPath -ExplicitPath $ConfigPath -DefaultDirectory $sshDir -DefaultLeaf "config"
$keyPath = Join-Path $sshDir $KeyName
$publicKeyPath = "$keyPath.pub"
$lanValue = if ($LanHost) { $LanHost } else { $PrimaryHost }
$primaryAlias = $AliasBase
$lanAlias = "$AliasBase-lan"

Ensure-Ed25519Key -KeyPath $keyPath -Comment "$AliasBase@$env:COMPUTERNAME"

$configBlock = Render-SshBlock `
    -PrimaryAlias $primaryAlias `
    -LanAlias $lanAlias `
    -PrimaryHostValue $PrimaryHost `
    -LanHostValue $lanValue `
    -RemoteUser $UserName `
    -IdentityFile $keyPath

Set-ManagedBlock -Path $configFile -Content $configBlock

$publicKey = Get-Content -Raw $publicKeyPath
Write-Host ""
Write-Host "Clave publica lista para alta en Ubuntu:"
Write-Host $publicKey.Trim()

if ($BootstrapWithPassword) {
    $bootstrapTarget = if ($BootstrapHost) { $BootstrapHost } else { $PrimaryHost }
    $escapedKey = $publicKey.Trim().Replace("'", "'\''")
    $remoteCommand = "umask 077; mkdir -p ~/.ssh; touch ~/.ssh/authorized_keys; grep -qxF '$escapedKey' ~/.ssh/authorized_keys || printf '%s`n' '$escapedKey' >> ~/.ssh/authorized_keys"
    Write-Host ""
    Write-Host "Instalando clave publica por SSH interactivo en $UserName@$bootstrapTarget ..."
    & ssh "$UserName@$bootstrapTarget" $remoteCommand
}

Write-Host ""
Write-Host "Config SSH actualizado en: $configFile"
Write-Host "Alias listos:"
Write-Host "  - $primaryAlias"
Write-Host "  - $lanAlias"
Write-Host ""
Write-Host "Prueba recomendada:"
Write-Host "  ssh $primaryAlias"
