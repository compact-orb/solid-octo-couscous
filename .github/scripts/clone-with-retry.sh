#!/usr/bin/env bash
# Shallow-clone a Git repository with bounded timeout and linear retry backoff.

set -euo pipefail
IFS=$'\n\t'

usage() {
    cat <<'EOF'
Usage: clone-with-retry.sh <repo_url> <dest_dir> [branch]

Shallow-clone a Git repository (single branch, depth 1) with up to 3 attempts,
per-attempt timeout, and linear backoff (5s, 10s).

Arguments:
  repo_url    Git repository URL or path to clone
  dest_dir    Destination directory for the clone
  branch      Branch name to clone (default: main)

Options:
  -h, --help  Show this help message and exit

Exit codes:
  0  Clone succeeded
  1  Clone failed after all attempts
  2  Invalid command-line arguments
EOF
}

if (( $# == 1 )) && [[ "${1}" == "-h" || "${1}" == "--help" ]]; then
    usage
    exit 0
fi

if (( $# < 2 || $# > 3 )); then
    printf 'ERROR: Expected 2 or 3 arguments (<repo_url> <dest_dir> [branch])\n' >&2
    usage >&2
    exit 2
fi

repo_url="${1}"
dest_dir="${2}"
if (( $# == 3 )); then
    branch="${3}"
else
    branch="main"
fi

if [[ -z "${repo_url}" || -z "${dest_dir}" || -z "${branch}" ]]; then
    printf 'ERROR: repo_url, dest_dir, and branch must be non-empty\n' >&2
    usage >&2
    exit 2
fi

max_attempts=3
for attempt in 1 2 3; do
    rm --force --recursive -- "${dest_dir}"
    if timeout --kill-after=10s 60s env GIT_TERMINAL_PROMPT=0 git clone \
        -c http.lowSpeedLimit=1000 \
        -c http.lowSpeedTime=30 \
        "--branch=${branch}" \
        --depth=1 \
        --single-branch \
        -- \
        "${repo_url}" \
        "${dest_dir}"; then
        exit 0
    fi
    if (( attempt < max_attempts )); then
        sleep $((attempt * 5))
    fi
done

printf 'ERROR: Failed to clone %s (branch %s) after %d attempts\n' \
    "${repo_url}" "${branch}" "${max_attempts}" >&2
exit 1
