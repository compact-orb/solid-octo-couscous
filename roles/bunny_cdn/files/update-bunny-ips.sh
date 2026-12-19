#!/usr/bin/env bash
set -euo pipefail
IFS=$'\n\t'

out="/etc/nginx/conf.d/bunny_ips.conf"
tmp="$(mktemp /etc/nginx/conf.d/.bunny_ips.conf.XXXXXX)"
bak=""
trap 'rm --force -- "${tmp}" "${bak}"' EXIT

url_v4="https://bunnycdn.com/api/system/edgeserverlist/plain"
url_v6="https://bunnycdn.com/api/system/edgeserverlist/ipv6/plain"

ips="$(
    curl --connect-timeout 10 --fail --max-time 30 --proto "=https" --silent --tlsv1.3 \
        "${url_v4}" "${url_v6}" | tr --delete '\r' | sed '/^$/d'
)"

if [[ -z "${ips}" ]] || grep --extended-regexp --invert-match --quiet '^[0-9a-fA-F.:/]+$' <<<"${ips}"; then
    printf 'ERROR: Invalid or empty Bunny CDN edge IP list\n' >&2
    exit 1
fi

{
    cat <<'EOF'
real_ip_header X-Forwarded-For;
real_ip_recursive on;

EOF
    sed 's/^/set_real_ip_from /; s/$/;/' <<<"${ips}"
    cat <<'EOF'

geo $realip_remote_addr $is_bunny_cdn {
    default 0;
EOF
    sed 's/^/    /; s/$/ 1;/' <<<"${ips}"
    printf '}\n'
} >"${tmp}"

chmod 0644 -- "${tmp}"
if [[ -f "${out}" ]]; then
    if cmp --silent -- "${tmp}" "${out}"; then
        exit 0
    fi
    bak="$(mktemp /etc/nginx/conf.d/.bunny_ips.bak.XXXXXX)"
    cp --preserve=mode -- "${out}" "${bak}"
fi
mv --force -- "${tmp}" "${out}"

if command -v nginx >/dev/null 2>&1; then
    if ! nginx -t >/dev/null 2>&1; then
        [[ -n "${bak}" ]] && mv --force -- "${bak}" "${out}"
        printf 'ERROR: nginx -t failed with updated bunny_ips.conf\n' >&2
        exit 1
    fi
    if command -v systemctl >/dev/null 2>&1 &&
        systemctl is-active --quiet nginx.service; then
        systemctl reload nginx.service || true
    fi
fi

printf 'Updated %s\n' "${out}"
