#!/usr/bin/env bash
# Shared renderer for system service templates. The template remains portable;
# installers materialize the checkout and account that invoked them.

tfg_systemd_unit_dir() {
  local unit_dir="${TFG_SYSTEMD_UNIT_DIR:-/etc/systemd/system}"
  if [[ "$unit_dir" != /* || "$unit_dir" == *$'\n'* || "$unit_dir" == *$'\r'* ]]; then
    printf 'ERROR: systemd unit directory must be an absolute single-line path: %s\n' "$unit_dir" >&2
    return 2
  fi
  printf '%s\n' "$unit_dir"
}

tfg_resolve_systemd_service_identity() {
  local service_user service_group service_home

  service_user="${TFG_SYSTEMD_SERVICE_USER:-${SUDO_USER:-${USER:-}}}"
  if [[ -z "$service_user" ]] || ! id "$service_user" >/dev/null 2>&1; then
    printf 'ERROR: systemd service user does not exist: %s\n' "$service_user" >&2
    return 2
  fi

  service_group="${TFG_SYSTEMD_SERVICE_GROUP:-$(id -gn "$service_user")}"
  if [[ -z "$service_group" ]] || ! getent group "$service_group" >/dev/null 2>&1; then
    printf 'ERROR: systemd service group does not exist: %s\n' "$service_group" >&2
    return 2
  fi

  service_home="$(getent passwd "$service_user" | awk -F: 'NR == 1 {print $6}')"
  if [[ -z "$service_home" ]] || [[ "$service_home" != /* ]]; then
    printf 'ERROR: systemd service home is not an absolute path for: %s\n' "$service_user" >&2
    return 2
  fi

  TFG_SYSTEMD_SERVICE_USER_RESOLVED="$service_user"
  TFG_SYSTEMD_SERVICE_GROUP_RESOLVED="$service_group"
  TFG_SYSTEMD_SERVICE_HOME_RESOLVED="$service_home"
}

tfg_validate_systemd_template_value() {
  local label="$1"
  local value="$2"

  if [[ -z "$value" || "$value" == *$'\n'* || "$value" == *$'\r'* ]] \
    || [[ "$value" == *$'\t'* || "$value" == *'"'* || "$value" == *\\* || "$value" == *'%'* ]]; then
    printf 'ERROR: unsafe %s for a systemd template.\n' "$label" >&2
    return 2
  fi
}

tfg_escape_systemd_template_value() {
  local value="$1"

  printf '%s\n' "${value// /\\x20}"
}

tfg_render_systemd_unit() {
  local template="$1"
  local output="$2"
  local repo_root="$3"
  local temporary line
  local repo_root_escaped service_user_escaped service_group_escaped service_home_escaped

  if [[ ! -f "$template" ]]; then
    printf 'ERROR: unit template not found: %s\n' "$template" >&2
    return 2
  fi
  if [[ "$repo_root" != /* || ! -d "$repo_root" ]]; then
    printf 'ERROR: repository root must be an existing absolute directory: %s\n' "$repo_root" >&2
    return 2
  fi

  tfg_resolve_systemd_service_identity || return 2
  tfg_validate_systemd_template_value "repository root" "$repo_root" || return 2
  tfg_validate_systemd_template_value \
    "service user" "$TFG_SYSTEMD_SERVICE_USER_RESOLVED" || return 2
  tfg_validate_systemd_template_value \
    "service group" "$TFG_SYSTEMD_SERVICE_GROUP_RESOLVED" || return 2
  tfg_validate_systemd_template_value \
    "service home" "$TFG_SYSTEMD_SERVICE_HOME_RESOLVED" || return 2

  repo_root_escaped="$(tfg_escape_systemd_template_value "$repo_root")"
  service_user_escaped="$(tfg_escape_systemd_template_value "$TFG_SYSTEMD_SERVICE_USER_RESOLVED")"
  service_group_escaped="$(tfg_escape_systemd_template_value "$TFG_SYSTEMD_SERVICE_GROUP_RESOLVED")"
  service_home_escaped="$(tfg_escape_systemd_template_value "$TFG_SYSTEMD_SERVICE_HOME_RESOLVED")"

  temporary="${output}.tmp.$$"
  if ! while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line//__TFG_REPO_ROOT__/$repo_root_escaped}"
    line="${line//__TFG_SERVICE_USER__/$service_user_escaped}"
    line="${line//__TFG_SERVICE_GROUP__/$service_group_escaped}"
    line="${line//__TFG_SERVICE_HOME__/$service_home_escaped}"
    printf '%s\n' "$line"
  done <"$template" >"$temporary"; then
    rm -f "$temporary"
    return 2
  fi

  if grep -qE '__TFG_[A-Z0-9_]+__' "$temporary"; then
    rm -f "$temporary"
    printf 'ERROR: unresolved systemd template token in: %s\n' "$template" >&2
    return 2
  fi
  if ! mv "$temporary" "$output"; then
    rm -f "$temporary"
    return 2
  fi
}

tfg_install_systemd_unit_template() {
  local template="$1"
  local target="$2"
  local repo_root="$3"
  local rendered

  if ! rendered="$(mktemp "${TMPDIR:-/tmp}/tfg-systemd-unit.XXXXXX")"; then
    printf 'ERROR: could not create a temporary systemd unit.\n' >&2
    return 2
  fi
  if ! tfg_render_systemd_unit "$template" "$rendered" "$repo_root"; then
    rm -f "$rendered"
    return 2
  fi

  # Callers inspect this flag before deciding whether daemon-reload is needed.
  # shellcheck disable=SC2034
  TFG_SYSTEMD_UNIT_CHANGED="no"
  if [[ ! -f "$target" ]] || ! cmp -s "$rendered" "$target"; then
    if ! sudo install -o root -g root -m 0644 "$rendered" "$target"; then
      rm -f "$rendered"
      return 2
    fi
    # shellcheck disable=SC2034
    TFG_SYSTEMD_UNIT_CHANGED="yes"
  fi
  rm -f "$rendered"
}

tfg_verify_installed_systemd_unit_template() {
  local template="$1"
  local target="$2"
  local repo_root="$3"
  local verification_dir rendered unit_name dependency

  if ! verification_dir="$(mktemp -d "${TMPDIR:-/tmp}/tfg-systemd-verify.XXXXXX")"; then
    printf 'ERROR: could not create a temporary systemd verification directory.\n' >&2
    return 2
  fi
  unit_name="$(basename "$target")"
  rendered="$verification_dir/$unit_name"
  if ! tfg_render_systemd_unit "$template" "$rendered" "$repo_root"; then
    rm -rf "$verification_dir"
    return 2
  fi

  # Verify only this generated unit. Loading the complete host graph can fail
  # because of unrelated distro/driver units and would make this check noisy.
  for dependency in \
    sysinit.target basic.target shutdown.target network.target \
    network-online.target multi-user.target; do
    printf '[Unit]\nDescription=TFG verification stub %s\n' "$dependency" \
      >"$verification_dir/$dependency"
  done
  if ! SYSTEMD_UNIT_PATH="$verification_dir" systemd-analyze verify "$rendered"; then
    rm -rf "$verification_dir"
    return 2
  fi
  if [[ ! -f "$target" ]]; then
    rm -rf "$verification_dir"
    printf 'ERROR: systemd unit is not installed: %s\n' "$target" >&2
    return 2
  fi
  if ! cmp -s "$rendered" "$target"; then
    rm -rf "$verification_dir"
    printf 'ERROR: installed systemd unit is stale: %s\n' "$target" >&2
    return 2
  fi
  rm -rf "$verification_dir"
}
