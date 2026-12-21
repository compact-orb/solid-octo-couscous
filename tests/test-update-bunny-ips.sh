#!/usr/bin/env bash
set -euo pipefail
IFS=$'\n\t'

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
script_under_test="${repo_root}/roles/bunny_cdn/files/update-bunny-ips.sh"

run_dir="$(mktemp --directory)"
server_pid=""

cleanup() {
    if [[ -n "${server_pid}" ]]; then
        kill "${server_pid}" 2>/dev/null || true
        wait "${server_pid}" 2>/dev/null || true
    fi
    rm --force --recursive -- "${run_dir}"
}
trap cleanup EXIT

mkdir --parents -- "${run_dir}/bin" "${run_dir}/conf.d" "${run_dir}/www"
port_file="${run_dir}/port"

python3 - "${run_dir}/www" "${port_file}" <<'EOF' &
import http.server
import os
import socketserver
import sys

www_dir, port_file = sys.argv[1:3]
os.chdir(www_dir)


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        return


class QuietTCPServer(socketserver.TCPServer):
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        return


with QuietTCPServer(("127.0.0.1", 0), QuietHandler) as httpd:
    port = httpd.server_address[1]
    with open(port_file, "w", encoding="ascii") as handle:
        handle.write(str(port))
    httpd.serve_forever()
EOF
server_pid="$!"

for (( i = 0; i < 50; i++ )); do
    if [[ -s "${port_file}" ]]; then
        break
    fi
    sleep 0.1
done

if [[ ! -s "${port_file}" ]]; then
    printf 'ERROR: Mock HTTP server did not start\n' >&2
    exit 1
fi
port="$(<"${port_file}")"
real_curl="$(command -v curl)"

cat >"${run_dir}/bin/curl" <<EOF
#!/usr/bin/env bash
set -euo pipefail
IFS=\$'\\n\\t'

has_connect_timeout=0
has_fail=0
has_max_filesize=0
has_max_time=0
has_proto=0
has_retry=0
has_retry_connrefused=0
has_retry_delay=0
has_retry_max_time=0
has_show_error=0
has_silent=0
has_tlsv13=0
output_path=""
urls=()

while (( \$# > 0 )); do
    case "\${1}" in
        --connect-timeout)
            [[ "\${2:-}" == "10" ]] && has_connect_timeout=1
            shift 2
            ;;
        --fail)
            has_fail=1
            shift
            ;;
        --max-filesize)
            [[ "\${2:-}" == "1048576" ]] && has_max_filesize=1
            shift 2
            ;;
        --max-time)
            [[ "\${2:-}" == "30" ]] && has_max_time=1
            shift 2
            ;;
        --output)
            output_path="\${2:-}"
            shift 2
            ;;
        --proto)
            [[ "\${2:-}" == "=https" ]] && has_proto=1
            shift 2
            ;;
        --retry)
            [[ "\${2:-}" == "3" ]] && has_retry=1
            shift 2
            ;;
        --retry-connrefused)
            has_retry_connrefused=1
            shift
            ;;
        --retry-delay)
            [[ "\${2:-}" == "2" ]] && has_retry_delay=1
            shift 2
            ;;
        --retry-max-time)
            [[ "\${2:-}" == "60" ]] && has_retry_max_time=1
            shift 2
            ;;
        --show-error)
            has_show_error=1
            shift
            ;;
        --silent)
            has_silent=1
            shift
            ;;
        --tlsv1.3)
            has_tlsv13=1
            shift
            ;;
        --)
            shift
            while (( \$# > 0 )); do
                urls+=("\${1}")
                shift
            done
            ;;
        https://*)
            urls+=("\${1}")
            shift
            ;;
        *)
            printf 'ERROR: Unexpected curl argument: %s\\n' "\${1}" >&2
            exit 2
            ;;
    esac
done

if (( has_connect_timeout == 0 || has_fail == 0 || has_max_filesize == 0 || \
    has_max_time == 0 || has_proto == 0 || has_retry == 0 || \
    has_retry_connrefused == 0 || has_retry_delay == 0 || \
    has_retry_max_time == 0 || has_show_error == 0 || \
    has_silent == 0 || has_tlsv13 == 0 )); then
    printf 'ERROR: Missing required curl hardening flags\\n' >&2
    exit 2
fi

if (( \${#urls[@]} != 1 )); then
    printf 'ERROR: Expected exactly 1 URL per curl call, got %d\\n' "\${#urls[@]}" >&2
    exit 2
fi

case "\${urls[0]}" in
    "https://bunnycdn.com/api/system/edgeserverlist/plain")
        local_url="http://127.0.0.1:${port}/v4.txt"
        ;;
    "https://bunnycdn.com/api/system/edgeserverlist/ipv6/plain")
        local_url="http://127.0.0.1:${port}/v6.txt"
        ;;
    *)
        printf 'ERROR: Unexpected URL: %s\\n' "\${urls[0]}" >&2
        exit 2
        ;;
esac

exec "${real_curl}" --fail --max-filesize 1048576 --show-error --silent \
    --output "\${output_path}" -- "\${local_url}"
EOF
chmod 0755 -- "${run_dir}/bin/curl"

cat >"${run_dir}/bin/nginx" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf 'nginx: the configuration file /etc/nginx/nginx.conf syntax is ok\n' >&2
printf 'nginx: configuration file /etc/nginx/nginx.conf test is successful\n' >&2
exit 0
EOF
chmod 0755 -- "${run_dir}/bin/nginx"

cat >"${run_dir}/bin/systemctl" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
exit 1
EOF
chmod 0755 -- "${run_dir}/bin/systemctl"

out_file="${run_dir}/conf.d/bunny_ips.conf"

run_updater() {
    PATH="${run_dir}/bin:${PATH}" BUNNY_IPS_OUT="${out_file}" \
        bash "${script_under_test}"
}

assert_rejects() {
    local name="${1}"
    local v4_body="${2}"
    local v6_body="${3}"
    local before_hash=""
    local after_hash=""

    printf '%b' "${v4_body}" >"${run_dir}/www/v4.txt"
    printf '%b' "${v6_body}" >"${run_dir}/www/v6.txt"

    if [[ -f "${out_file}" ]]; then
        before_hash="$(sha256sum -- "${out_file}")"
    fi

    if run_updater >/dev/null 2>&1; then
        printf 'FAIL: Expected rejection for case: %s\n' "${name}" >&2
        exit 1
    fi

    if [[ -n "${before_hash}" ]]; then
        after_hash="$(sha256sum -- "${out_file}")"
        if [[ "${before_hash}" != "${after_hash}" ]]; then
            printf 'FAIL: bunny_ips.conf was modified on rejected case: %s\n' "${name}" >&2
            exit 1
        fi
    elif [[ -e "${out_file}" ]]; then
        printf 'FAIL: bunny_ips.conf was created on rejected case: %s\n' "${name}" >&2
        exit 1
    fi

    printf 'PASS (rejected): %s\n' "${name}"
}

# 0. CLI flags (-h, --help, unknown/extra args) exit before touching files or invoking curl
cli_bin="${run_dir}/cli_bin"
cli_tmp="${run_dir}/cli_tmp"
cli_out="${run_dir}/conf.d/cli_untouched.conf"
curl_called_marker="${run_dir}/cli_curl_called"
mkdir --parents -- "${cli_bin}" "${cli_tmp}"
cat >"${cli_bin}/curl" <<EOF
#!/usr/bin/env bash
printf 'curl invoked with: %s\n' "\$*" >"${curl_called_marker}"
exit 99
EOF
chmod 0755 -- "${cli_bin}/curl"

for help_flag in -h --help; do
    stdout_file="${run_dir}/cli_help.stdout"
    stderr_file="${run_dir}/cli_help.stderr"
    rc=0
    PATH="${cli_bin}:${PATH}" TMPDIR="${cli_tmp}" BUNNY_IPS_OUT="${cli_out}" \
        bash "${script_under_test}" "${help_flag}" \
        >"${stdout_file}" 2>"${stderr_file}" || rc=$?
    if (( rc != 0 )); then
        printf 'FAIL: Expected exit 0 for %s, got %d\n' "${help_flag}" "${rc}" >&2
        exit 1
    fi
    if [[ -s "${stderr_file}" ]]; then
        printf 'FAIL: Expected empty stderr for %s, got:\n' "${help_flag}" >&2
        cat "${stderr_file}" >&2
        exit 1
    fi
    grep --fixed-strings --quiet 'Usage: update-bunny-ips.sh' "${stdout_file}"
    if [[ -e "${curl_called_marker}" || -e "${cli_out}" ]]; then
        printf 'FAIL: %s invoked curl or touched target file\n' "${help_flag}" >&2
        exit 1
    fi
    if [[ -n "$(ls -A "${cli_tmp}")" ]]; then
        printf 'FAIL: %s created temporary files\n' "${help_flag}" >&2
        exit 1
    fi
done
printf 'PASS (cli help): -h and --help print usage to stdout, exit 0, and skip curl\n'

for bad_case in "--bogus" "extra-arg" "--help|--extra"; do
    stdout_file="${run_dir}/cli_bad.stdout"
    stderr_file="${run_dir}/cli_bad.stderr"
    IFS='|' read -r -a bad_args <<<"${bad_case}"
    rc=0
    PATH="${cli_bin}:${PATH}" TMPDIR="${cli_tmp}" BUNNY_IPS_OUT="${cli_out}" \
        bash "${script_under_test}" "${bad_args[@]}" \
        >"${stdout_file}" 2>"${stderr_file}" || rc=$?
    if (( rc != 2 )); then
        printf 'FAIL: Expected exit 2 for %s, got %d\n' "${bad_case}" "${rc}" >&2
        exit 1
    fi
    if [[ -s "${stdout_file}" ]]; then
        printf 'FAIL: Expected empty stdout for %s, got:\n' "${bad_case}" >&2
        cat "${stdout_file}" >&2
        exit 1
    fi
    grep --fixed-strings --quiet 'Usage: update-bunny-ips.sh' "${stderr_file}"
    if [[ -e "${curl_called_marker}" || -e "${cli_out}" ]]; then
        printf 'FAIL: %s invoked curl or touched target file\n' "${bad_case}" >&2
        exit 1
    fi
    if [[ -n "$(ls -A "${cli_tmp}")" ]]; then
        printf 'FAIL: %s created temporary files\n' "${bad_case}" >&2
        exit 1
    fi
done
printf 'PASS (cli invalid): invalid flags exit 2 on stderr and skip curl\n'

# 1. Reject 0.0.0.0/0 and ::/0 before any bunny_ips.conf exists
assert_rejects "wildcard 0.0.0.0/0 and ::/0" "0.0.0.0/0\n" "::/0\n"

# 2. Accept valid public IPv4 and IPv6 hosts and bounded CIDRs (including CRLF and no trailing newline on v4)
printf '185.93.2.1\r\n185.93.2.0/24' >"${run_dir}/www/v4.txt"
printf '2a02:6ea0:c000::1\r\n2a02:6ea0:c001::/48\n' >"${run_dir}/www/v6.txt"
stderr_file="${run_dir}/nginx_ok.stderr"
output="$(run_updater 2>"${stderr_file}")"
if [[ "${output}" != "Updated ${out_file}" ]]; then
    printf 'FAIL: Expected Updated message, got: %s\n' "${output}" >&2
    exit 1
fi
if [[ -s "${stderr_file}" ]]; then
    printf 'FAIL: Expected empty stderr on successful update, got:\n' >&2
    cat "${stderr_file}" >&2
    exit 1
fi
grep --fixed-strings --quiet 'set_real_ip_from 185.93.2.1;' "${out_file}"
grep --fixed-strings --quiet 'set_real_ip_from 185.93.2.0/24;' "${out_file}"
grep --fixed-strings --quiet 'set_real_ip_from 2a02:6ea0:c000::1;' "${out_file}"
grep --fixed-strings --quiet 'set_real_ip_from 2a02:6ea0:c001::/48;' "${out_file}"
grep --fixed-strings --quiet '    185.93.2.1 1;' "${out_file}"
grep --fixed-strings --quiet '    2a02:6ea0:c001::/48 1;' "${out_file}"
printf 'PASS (accepted): valid public IPv4/IPv6 hosts and bounded CIDRs\n'

# 3. Unchanged feed exits 0 without reporting an update
output="$(run_updater)"
if [[ -n "${output}" ]]; then
    printf 'FAIL: Expected empty output on unchanged feed, got: %s\n' "${output}" >&2
    exit 1
fi
printf 'PASS (unchanged): skipped rewrite on identical feed\n'

# 4. Reject broad, private, loopback, link-local, multicast, non-strict, wrong-family, malformed, and empty feeds
assert_rejects "broad IPv4 /23" "185.93.0.0/23\n" "2a02:6ea0:c000::1\n"
assert_rejects "broad IPv6 /47" "185.93.2.1\n" "2a02:6ea0::/47\n"
assert_rejects "IPv4 loopback" "127.0.0.1\n" "2a02:6ea0:c000::1\n"
assert_rejects "IPv6 loopback" "185.93.2.1\n" "::1\n"
assert_rejects "RFC 1918 10.0.0.0/8" "10.0.0.0/8\n" "2a02:6ea0:c000::1\n"
assert_rejects "RFC 1918 192.168.1.1" "192.168.1.1\n" "2a02:6ea0:c000::1\n"
assert_rejects "IPv6 ULA fc00::1" "185.93.2.1\n" "fc00::1\n"
assert_rejects "IPv4 link-local" "169.254.1.1\n" "2a02:6ea0:c000::1\n"
assert_rejects "IPv6 link-local" "185.93.2.1\n" "fe80::1\n"
assert_rejects "IPv4 multicast" "224.0.0.1\n" "2a02:6ea0:c000::1\n"
assert_rejects "IPv6 multicast" "185.93.2.1\n" "ff02::1\n"
assert_rejects "non-strict CIDR host bits" "185.93.2.1/24\n" "2a02:6ea0:c000::1\n"
assert_rejects "IPv6 in IPv4 feed" "2a02:6ea0:c000::1\n" "2a02:6ea0:c000::1\n"
assert_rejects "IPv4 in IPv6 feed" "185.93.2.1\n" "185.93.2.1\n"
assert_rejects "malformed NGINX injection" "185.93.2.1; allow all;\n" "2a02:6ea0:c000::1\n"
assert_rejects "malformed non-IP token" "not-an-ip\n" "2a02:6ea0:c000::1\n"
assert_rejects "leading whitespace" " 185.93.2.1\n" "2a02:6ea0:c000::1\n"
assert_rejects "empty IPv4 feed" "" "2a02:6ea0:c000::1\n"
assert_rejects "empty IPv6 feed" "185.93.2.1\n" ""

# 5. Reject oversized feed (> 1048576 bytes)
python3 - "${run_dir}/www/v4.txt" <<'EOF'
import sys

with open(sys.argv[1], "w", encoding="ascii") as handle:
    line = "185.93.2.1\n"
    handle.write(line * (1048576 // len(line) + 2))
EOF
printf '2a02:6ea0:c000::1\n' >"${run_dir}/www/v6.txt"
before_hash="$(sha256sum -- "${out_file}")"
if run_updater >/dev/null 2>&1; then
    printf 'FAIL: Expected rejection for oversized feed\n' >&2
    exit 1
fi
after_hash="$(sha256sum -- "${out_file}")"
if [[ "${before_hash}" != "${after_hash}" ]]; then
    printf 'FAIL: bunny_ips.conf was modified on oversized feed\n' >&2
    exit 1
fi
printf 'PASS (rejected): oversized feed (> 1048576 bytes)\n'

# 6. First-run nginx -t failure removes newly created target, preserves stderr, and exits non-zero
cat >"${run_dir}/bin/nginx" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf 'nginx: [emerg] synthetic test syntax failure\n' >&2
exit 1
EOF
chmod 0755 -- "${run_dir}/bin/nginx"

first_run_out="${run_dir}/conf.d/bunny_ips_first_run.conf"
printf '185.93.2.1\n' >"${run_dir}/www/v4.txt"
printf '2a02:6ea0:c000::1\n' >"${run_dir}/www/v6.txt"
stderr_file="${run_dir}/nginx_first_run.stderr"
if PATH="${run_dir}/bin:${PATH}" BUNNY_IPS_OUT="${first_run_out}" \
    bash "${script_under_test}" >/dev/null 2>"${stderr_file}"; then
    printf 'FAIL: Expected non-zero exit on first-run nginx -t failure\n' >&2
    exit 1
fi
if [[ -e "${first_run_out}" ]]; then
    printf 'FAIL: Newly created target file was not removed after first-run nginx -t failure\n' >&2
    exit 1
fi
grep --fixed-strings --quiet 'nginx: [emerg] synthetic test syntax failure' "${stderr_file}"
grep --fixed-strings --quiet "ERROR: nginx -t failed with updated ${first_run_out}" "${stderr_file}"
if compgen -G "${run_dir}/conf.d/.bunny_ips.*" >/dev/null; then
    printf 'FAIL: Leftover temporary files found after first-run nginx -t failure\n' >&2
    exit 1
fi
printf 'PASS (first-run rollback): removed target and preserved nginx -t stderr\n'

# 7. Existing-file nginx -t failure restores previous file and preserves stderr
printf '185.93.2.99\n' >"${run_dir}/www/v4.txt"
printf '2a02:6ea0:c000::99\n' >"${run_dir}/www/v6.txt"
before_hash="$(sha256sum -- "${out_file}")"
stderr_file="${run_dir}/nginx_existing.stderr"
if run_updater >/dev/null 2>"${stderr_file}"; then
    printf 'FAIL: Expected non-zero exit on existing-file nginx -t failure\n' >&2
    exit 1
fi
after_hash="$(sha256sum -- "${out_file}")"
if [[ "${before_hash}" != "${after_hash}" ]]; then
    printf 'FAIL: Existing bunny_ips.conf was not restored after nginx -t failure\n' >&2
    exit 1
fi
grep --fixed-strings --quiet 'nginx: [emerg] synthetic test syntax failure' "${stderr_file}"
grep --fixed-strings --quiet "ERROR: nginx -t failed with updated ${out_file}" "${stderr_file}"
if compgen -G "${run_dir}/conf.d/.bunny_ips.*" >/dev/null; then
    printf 'FAIL: Leftover temporary files found after existing-file nginx -t failure\n' >&2
    exit 1
fi
printf 'PASS (existing rollback): restored target and preserved nginx -t stderr\n'

# 8. systemctl reload nginx.service failure rolls back target, preserves stderr, cleans temp files, and recovers on retry
cat >"${run_dir}/bin/nginx" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
exit 0
EOF
chmod 0755 -- "${run_dir}/bin/nginx"

cat >"${run_dir}/bin/systemctl" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
if [[ "${1:-}" == "is-active" ]]; then
    exit 0
fi
if [[ "${1:-}" == "reload" && "${2:-}" == "nginx.service" ]]; then
    printf 'Job for nginx.service failed.\n' >&2
    exit 1
fi
exit 1
EOF
chmod 0755 -- "${run_dir}/bin/systemctl"

# 8a. Existing-file reload failure restores previous file and exits 1
before_hash="$(sha256sum -- "${out_file}")"
stderr_file="${run_dir}/systemctl_reload_existing.stderr"
rc=0
run_updater >/dev/null 2>"${stderr_file}" || rc=$?
if (( rc != 1 )); then
    printf 'FAIL: Expected exit 1 when systemctl reload nginx.service fails on existing file, got %d\n' \
        "${rc}" >&2
    exit 1
fi
after_hash="$(sha256sum -- "${out_file}")"
if [[ "${before_hash}" != "${after_hash}" ]]; then
    printf 'FAIL: Existing bunny_ips.conf was not restored after systemctl reload failure\n' >&2
    exit 1
fi
grep --fixed-strings --quiet 'Job for nginx.service failed.' "${stderr_file}"
grep --fixed-strings --quiet "ERROR: systemctl reload nginx.service failed with updated ${out_file}" \
    "${stderr_file}"
if compgen -G "${run_dir}/conf.d/.bunny_ips.*" >/dev/null; then
    printf 'FAIL: Leftover temporary files found after existing-file reload failure\n' >&2
    exit 1
fi
printf 'PASS (reload failure existing rollback): restored target and preserved systemctl stderr\n'

# 8b. First-run reload failure removes newly created target and exits 1
first_run_reload_out="${run_dir}/conf.d/bunny_ips_first_run_reload.conf"
stderr_file="${run_dir}/systemctl_reload_first_run.stderr"
rc=0
PATH="${run_dir}/bin:${PATH}" BUNNY_IPS_OUT="${first_run_reload_out}" \
    bash "${script_under_test}" >/dev/null 2>"${stderr_file}" || rc=$?
if (( rc != 1 )); then
    printf 'FAIL: Expected exit 1 when systemctl reload nginx.service fails on first run, got %d\n' \
        "${rc}" >&2
    exit 1
fi
if [[ -e "${first_run_reload_out}" ]]; then
    printf 'FAIL: Newly created target file was not removed after first-run reload failure\n' >&2
    exit 1
fi
grep --fixed-strings --quiet 'Job for nginx.service failed.' "${stderr_file}"
grep --fixed-strings --quiet \
    "ERROR: systemctl reload nginx.service failed with updated ${first_run_reload_out}" \
    "${stderr_file}"
if compgen -G "${run_dir}/conf.d/.bunny_ips.*" >/dev/null; then
    printf 'FAIL: Leftover temporary files found after first-run reload failure\n' >&2
    exit 1
fi
printf 'PASS (reload failure first-run rollback): removed target and preserved systemctl stderr\n'

# 8c. Follow-up healthy run with the same IP feed reloads NGINX and updates bunny_ips.conf
reload_log="${run_dir}/systemctl_reload.log"
cat >"${run_dir}/bin/systemctl" <<EOF
#!/usr/bin/env bash
set -euo pipefail
if [[ "\${1:-}" == "is-active" ]]; then
    exit 0
fi
if [[ "\${1:-}" == "reload" && "\${2:-}" == "nginx.service" ]]; then
    printf '%s %s\n' "\${1}" "\${2}" >>"${reload_log}"
    exit 0
fi
exit 1
EOF
chmod 0755 -- "${run_dir}/bin/systemctl"

stderr_file="${run_dir}/systemctl_reload_recovery.stderr"
output="$(run_updater 2>"${stderr_file}")"
if [[ "${output}" != "Updated ${out_file}" ]]; then
    printf 'FAIL: Expected Updated message on post-rollback retry, got: %s\n' "${output}" >&2
    exit 1
fi
if [[ -s "${stderr_file}" ]]; then
    printf 'FAIL: Expected empty stderr on post-rollback retry, got:\n' >&2
    cat "${stderr_file}" >&2
    exit 1
fi
if [[ ! -s "${reload_log}" ]] ||
    ! grep --fixed-strings --quiet 'reload nginx.service' "${reload_log}"; then
    printf 'FAIL: Expected systemctl reload nginx.service to be invoked on retry\n' >&2
    exit 1
fi
grep --fixed-strings --quiet 'set_real_ip_from 185.93.2.99;' "${out_file}"
grep --fixed-strings --quiet 'set_real_ip_from 2a02:6ea0:c000::99;' "${out_file}"
if compgen -G "${run_dir}/conf.d/.bunny_ips.*" >/dev/null; then
    printf 'FAIL: Leftover temporary files found after post-rollback retry\n' >&2
    exit 1
fi
printf 'PASS (reload recovery): subsequent healthy run reloaded NGINX and updated target\n'

# 9. curl HTTP failure surfaces diagnostic stderr via --show-error and preserves existing target
rm --force -- "${run_dir}/www/v4.txt"
before_hash="$(sha256sum -- "${out_file}")"
stderr_file="${run_dir}/curl_fail.stderr"
if run_updater >/dev/null 2>"${stderr_file}"; then
    printf 'FAIL: Expected non-zero exit on curl HTTP 404 failure\n' >&2
    exit 1
fi
after_hash="$(sha256sum -- "${out_file}")"
if [[ "${before_hash}" != "${after_hash}" ]]; then
    printf 'FAIL: Existing bunny_ips.conf was modified on curl failure\n' >&2
    exit 1
fi
if [[ ! -s "${stderr_file}" ]]; then
    printf 'FAIL: Expected curl --show-error diagnostic on stderr\n' >&2
    exit 1
fi
grep --fixed-strings --quiet 'curl:' "${stderr_file}"
printf 'PASS (curl failure): surfaced curl stderr diagnostic and preserved target\n'

printf 'All update-bunny-ips.sh regression tests passed.\n'
