#!/usr/bin/env bash
set -euo pipefail
IFS=$'\n\t'

usage() {
    cat << 'EOF'
Usage: update-bunny-ips.sh [--help|-h]

Fetch Bunny CDN IPv4 and IPv6 edge IP lists, validate them, and update
/etc/nginx/conf.d/bunny_ips.conf (or $BUNNY_IPS_OUT).

Options:
  --help, -h  Show this help message and exit

Exit codes:
  0  Allowlist updated or already up to date (or --help displayed)
  1  Fetch, validation, NGINX test, or reload failed
  2  Invalid command-line arguments
EOF
}

if (( $# > 0 )); then
    case "${1}" in
        -h|--help)
            if (( $# > 1 )); then
                printf 'ERROR: Unexpected argument: %s\n' "${2}" >&2
                usage >&2
                exit 2
            fi
            usage
            exit 0
            ;;
        *)
            printf 'ERROR: Unknown argument: %s\n' "${1}" >&2
            usage >&2
            exit 2
            ;;
    esac
fi

out="${BUNNY_IPS_OUT:-/etc/nginx/conf.d/bunny_ips.conf}"
out_dir="$(dirname -- "${out}")"
tmp=""
bak=""
raw_v4=""
raw_v6=""

cleanup() {
    local path
    for path in "${tmp}" "${bak}" "${raw_v4}" "${raw_v6}"; do
        if [[ -n "${path}" ]]; then
            rm --force -- "${path}"
        fi
    done
}
trap cleanup EXIT

rollback_target() {
    if [[ -n "${bak}" ]]; then
        mv --force -- "${bak}" "${out}"
        bak=""
    else
        rm --force -- "${out}"
    fi
}

url_v4="https://bunnycdn.com/api/system/edgeserverlist/plain"
url_v6="https://bunnycdn.com/api/system/edgeserverlist/ipv6/plain"
max_bytes=1048576

raw_v4="$(mktemp)"
raw_v6="$(mktemp)"

curl --connect-timeout 10 --fail --max-filesize "${max_bytes}" --max-time 30 \
    --output "${raw_v4}" --proto "=https" --retry 3 --retry-connrefused \
    --retry-delay 2 --retry-max-time 60 --show-error --silent --tlsv1.3 -- \
    "${url_v4}"
curl --connect-timeout 10 --fail --max-filesize "${max_bytes}" --max-time 30 \
    --output "${raw_v6}" --proto "=https" --retry 3 --retry-connrefused \
    --retry-delay 2 --retry-max-time 60 --show-error --silent --tlsv1.3 -- \
    "${url_v6}"

if ! ips="$(
    python3 - "${raw_v4}" "${raw_v6}" "${max_bytes}" <<'EOF'
import ipaddress
import sys


def load_family(path, network_cls, min_prefix, max_bytes, label):
    with open(path, "rb") as handle:
        raw = handle.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(f"{label} list exceeds {max_bytes} bytes")
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{label} list contains non-ASCII bytes") from exc

    entries = []
    for raw_line in text.split("\n"):
        line = raw_line[:-1] if raw_line.endswith("\r") else raw_line
        if not line:
            continue
        net = network_cls(line, strict=True)
        if (
            net.prefixlen < min_prefix
            or not net.is_global
            or net.is_private
            or net.is_loopback
            or net.is_link_local
            or net.is_multicast
            or net.is_reserved
            or net.is_unspecified
        ):
            raise ValueError(f"Rejected non-public or overly broad {label} entry: {line}")
        formatted = (
            str(net.network_address)
            if net.prefixlen == net.max_prefixlen
            else str(net)
        )
        entries.append(formatted)

    if not entries:
        raise ValueError(f"Empty {label} edge IP list")
    return list(dict.fromkeys(entries))


def main():
    v4_path, v6_path, max_bytes_raw = sys.argv[1:4]
    max_bytes = int(max_bytes_raw)
    # Enforce /24 (IPv4) and /48 (IPv6) prefix floors so a compromised or
    # misconfigured feed cannot trust overly broad ranges (e.g. /0 or /8).
    v4 = load_family(v4_path, ipaddress.IPv4Network, 24, max_bytes, "IPv4")
    v6 = load_family(v6_path, ipaddress.IPv6Network, 48, max_bytes, "IPv6")
    for entry in v4 + v6:
        print(entry)


if __name__ == "__main__":
    try:
        main()
    except ValueError as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        sys.exit(1)
EOF
)"; then
    exit 1
fi

if [[ -z "${ips}" ]]; then
    printf 'ERROR: Empty Bunny CDN edge IP list\n' >&2
    exit 1
fi

tmp="$(mktemp "${out_dir}/.bunny_ips.conf.XXXXXX")"
{
    cat <<'EOF'
real_ip_header X-Forwarded-For;
real_ip_recursive on;

EOF
    sed 's/^/set_real_ip_from /; s/$/;/' <<<"${ips}"
    # Key geo on $realip_remote_addr (actual TCP peer before realip rewrites
    # $remote_addr from X-Forwarded-For) so clients cannot spoof $is_bunny_cdn.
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
    bak="$(mktemp "${out_dir}/.bunny_ips.bak.XXXXXX")"
    cp --preserve=mode -- "${out}" "${bak}"
fi
mv --force -- "${tmp}" "${out}"
tmp=""

if command -v nginx >/dev/null 2>&1; then
    nginx_test_out=""
    if ! nginx_test_out="$(nginx -t 2>&1)"; then
        rollback_target
        if [[ -n "${nginx_test_out}" ]]; then
            printf '%s\n' "${nginx_test_out}" >&2
        fi
        printf 'ERROR: nginx -t failed with updated %s\n' "${out}" >&2
        exit 1
    fi
    if command -v systemctl >/dev/null 2>&1 &&
        systemctl is-active --quiet nginx.service; then
        reload_out=""
        if ! reload_out="$(systemctl reload nginx.service 2>&1)"; then
            rollback_target
            if [[ -n "${reload_out}" ]]; then
                printf '%s\n' "${reload_out}" >&2
            fi
            printf 'ERROR: systemctl reload nginx.service failed with updated %s\n' \
                "${out}" >&2
            exit 1
        fi
    fi
fi

printf 'Updated %s\n' "${out}"
