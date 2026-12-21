#!/usr/bin/env bash
# Check parity of shared NGINX and Bunny CDN files against a sibling
# probable-doodle checkout, and optionally sync updates into it.

set -euo pipefail
IFS=$'\n\t'

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

SHARED_FILES=(
    roles/bunny_cdn/files/bunny_ips.conf
    roles/bunny_cdn/files/update-bunny-ips.service
    roles/bunny_cdn/files/update-bunny-ips.sh
    roles/bunny_cdn/files/update-bunny-ips.timer
    roles/bunny_cdn/handlers/main.yml
    roles/bunny_cdn/tasks/main.yml
    roles/nginx/handlers/main.yml
    roles/nginx/templates/vhost.conf
)

usage() {
    cat <<'EOF'
Usage: sync-probable-doodle.sh [options]

Check parity of the eight shared NGINX and Bunny CDN files against a local
probable-doodle checkout (default: ../probable-doodle), or copy them into it.

Options:
  --check           Check parity and print unified diffs (default)
  --sync            Copy the eight shared files into the target checkout
  -f, --force       Allow --sync to overwrite a dirty git working tree
  --target DIR      Path to the probable-doodle checkout
                    (default: ../probable-doodle relative to this repo)
  -h, --help        Show this help message and exit

Exit codes:
  0  All shared files match (or were synced cleanly)
  1  Drift detected, missing target/file, or dirty working tree without --force
  2  Invalid command-line arguments
EOF
}

mode=""
force=0
target_dir="${REPO_ROOT}/../probable-doodle"

while (( $# > 0 )); do
    case "${1}" in
        -h|--help)
            if (( $# != 1 )) || [[ -n "${mode}" ]] || (( force != 0 )); then
                printf 'ERROR: %s cannot be combined with other arguments\n' \
                    "${1}" >&2
                usage >&2
                exit 2
            fi
            usage
            exit 0
            ;;
        --check)
            if [[ -n "${mode}" && "${mode}" != "check" ]]; then
                printf 'ERROR: --check and --sync cannot be combined\n' >&2
                usage >&2
                exit 2
            fi
            mode="check"
            shift
            ;;
        --sync)
            if [[ -n "${mode}" && "${mode}" != "sync" ]]; then
                printf 'ERROR: --check and --sync cannot be combined\n' >&2
                usage >&2
                exit 2
            fi
            mode="sync"
            shift
            ;;
        -f|--force)
            force=1
            shift
            ;;
        --target)
            if (( $# < 2 )) || [[ -z "${2}" ]]; then
                printf 'ERROR: --target requires a non-empty directory path\n' >&2
                usage >&2
                exit 2
            fi
            target_dir="${2}"
            shift 2
            ;;
        --target=*)
            target_dir="${1#--target=}"
            if [[ -z "${target_dir}" ]]; then
                printf 'ERROR: --target requires a non-empty directory path\n' >&2
                usage >&2
                exit 2
            fi
            shift
            ;;
        *)
            printf 'ERROR: Unknown argument: %s\n' "${1}" >&2
            usage >&2
            exit 2
            ;;
    esac
done

if [[ -z "${mode}" ]]; then
    mode="check"
fi

if [[ "${mode}" == "check" && "${force}" -ne 0 ]]; then
    printf 'ERROR: --force is only valid with --sync\n' >&2
    usage >&2
    exit 2
fi

if [[ ! -d "${target_dir}" ]]; then
    printf 'ERROR: Target directory does not exist: %s\n' "${target_dir}" >&2
    exit 1
fi

for rel in "${SHARED_FILES[@]}"; do
    if [[ ! -f "${REPO_ROOT}/${rel}" ]]; then
        printf 'ERROR: Expected source file missing: %s\n' "${REPO_ROOT}/${rel}" >&2
        exit 1
    fi
done

check_parity() {
    local -a drifted_files=()
    local rel src dst

    for rel in "${SHARED_FILES[@]}"; do
        src="${REPO_ROOT}/${rel}"
        dst="${target_dir}/${rel}"
        if [[ ! -f "${dst}" ]]; then
            printf 'MISSING in target: %s\n' "${rel}"
            drifted_files+=("${rel}")
        elif ! diff -u \
            --label "solid-octo-couscous/${rel}" \
            --label "probable-doodle/${rel}" \
            -- "${src}" "${dst}"; then
            drifted_files+=("${rel}")
        fi
    done

    if (( ${#drifted_files[@]} > 0 )); then
        printf '\nFound %d drifted file(s) out of %d shared files:\n' \
            "${#drifted_files[@]}" "${#SHARED_FILES[@]}" >&2
        for rel in "${drifted_files[@]}"; do
            printf '  - %s\n' "${rel}" >&2
        done
        return 1
    fi

    printf 'All %d shared files match %s.\n' "${#SHARED_FILES[@]}" "${target_dir}"
    return 0
}

sync_files() {
    if git -C "${target_dir}" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
        local dirty_status
        dirty_status="$(git -C "${target_dir}" status --porcelain)"
        if [[ -n "${dirty_status}" && "${force}" -eq 0 ]]; then
            printf 'ERROR: Target git working tree is dirty: %s\n' "${target_dir}" >&2
            printf 'Commit, stash, or clean changes first, or pass --force to overwrite.\n' >&2
            return 1
        fi
    fi

    local -a updated_files=()
    local rel src dst
    for rel in "${SHARED_FILES[@]}"; do
        src="${REPO_ROOT}/${rel}"
        dst="${target_dir}/${rel}"
        if [[ ! -f "${dst}" ]] || ! cmp --silent -- "${src}" "${dst}"; then
            mkdir --parents -- "$(dirname -- "${dst}")"
            cp --remove-destination --preserve=mode -- "${src}" "${dst}"
            updated_files+=("${rel}")
        fi
    done

    for rel in "${SHARED_FILES[@]}"; do
        if ! cmp --silent -- "${REPO_ROOT}/${rel}" "${target_dir}/${rel}"; then
            printf 'ERROR: Post-sync parity check failed for %s\n' "${rel}" >&2
            return 1
        fi
    done

    if (( ${#updated_files[@]} == 0 )); then
        printf 'All %d shared files are already identical in %s.\n' \
            "${#SHARED_FILES[@]}" "${target_dir}"
    else
        printf 'Synced %d file(s) into %s:\n' \
            "${#updated_files[@]}" "${target_dir}"
        for rel in "${updated_files[@]}"; do
            printf '  - %s\n' "${rel}"
        done
        printf 'Review changes with: git -C %q diff\n' "${target_dir}"
    fi
    return 0
}

if [[ "${mode}" == "check" ]]; then
    check_parity
else
    sync_files
fi
