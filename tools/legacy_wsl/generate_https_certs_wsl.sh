#!/usr/bin/env bash
set -euo pipefail

wsl_root="${HOME}/TFG"
cert_dir="${wsl_root}/certs/mobile_local"
mkdir -p "$cert_dir"

dns_names="${TFG_CERT_DNS_NAMES:-localhost,tfg-local}"
ip_addresses="${TFG_CERT_IPS:-127.0.0.1}"
openssl_config="${cert_dir}/openssl-mobile.cnf"

IFS=',' read -r -a dns_array <<<"$dns_names"
IFS=',' read -r -a ip_array <<<"$ip_addresses"

{
  printf '%s\n' '[req]'
  printf '%s\n' 'default_bits = 4096'
  printf '%s\n' 'prompt = no'
  printf '%s\n' 'default_md = sha256'
  printf '%s\n' 'x509_extensions = v3_req'
  printf '%s\n' 'distinguished_name = req_distinguished_name'
  printf '%s\n' ''
  printf '%s\n' '[req_distinguished_name]'
  printf '%s\n' 'C = ES'
  printf '%s\n' 'ST = Madrid'
  printf '%s\n' 'L = Madrid'
  printf '%s\n' 'O = TFG'
  printf 'CN = %s\n' "${dns_array[0]}"
  printf '%s\n' ''
  printf '%s\n' '[v3_req]'
  printf '%s\n' 'subjectAltName = @alt_names'
  printf '%s\n' ''
  printf '%s\n' '[alt_names]'

  dns_index=1
  for dns_name in "${dns_array[@]}"; do
    trimmed_dns="$(printf '%s' "$dns_name" | xargs)"
    if [[ -n "$trimmed_dns" ]]; then
      printf 'DNS.%d = %s\n' "$dns_index" "$trimmed_dns"
      dns_index=$((dns_index + 1))
    fi
  done

  ip_index=1
  for ip_address in "${ip_array[@]}"; do
    trimmed_ip="$(printf '%s' "$ip_address" | xargs)"
    if [[ -n "$trimmed_ip" ]]; then
      printf 'IP.%d = %s\n' "$ip_index" "$trimmed_ip"
      ip_index=$((ip_index + 1))
    fi
  done
} >"$openssl_config"

openssl req \
  -x509 \
  -newkey rsa:4096 \
  -nodes \
  -keyout "${cert_dir}/key.pem" \
  -out "${cert_dir}/cert.pem" \
  -days 365 \
  -config "$openssl_config"

echo "Certificados generados en ${cert_dir}"
echo "Certificado: ${cert_dir}/cert.pem"
echo "Clave: ${cert_dir}/key.pem"
echo "DNS incluidos: ${dns_names}"
echo "IPs incluidas: ${ip_addresses}"
