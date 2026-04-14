#!/usr/bin/env bash
set -euo pipefail

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Este script debe ejecutarse como root dentro de WSL." >&2
  exit 1
fi

cat > /etc/wsl.conf <<'EOF'
[boot]
systemd=true

[user]
default=ijpg1

[network]
generateResolvConf=false
EOF

rm -f /etc/resolv.conf
cat > /etc/resolv.conf <<'EOF'
nameserver 1.1.1.1
nameserver 8.8.8.8
EOF
chmod 644 /etc/resolv.conf

echo "WSL DNS configurado. Ejecuta 'wsl.exe --shutdown' desde Windows para aplicar completamente."
