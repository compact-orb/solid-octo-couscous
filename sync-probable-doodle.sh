#!/usr/bin/env bash
# Check parity of shared NGINX and Bunny CDN files against a sibling
# probable-doodle checkout, and optionally sync updates into it.

set -euo pipefail
IFS=$'\n\t'

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

SHARED_FILES=()

discover_shared_files() {
    local source_bunny_dir="${REPO_ROOT}/roles/bunny_cdn"
    local -a discovered=()
    local -a bunny_files=()
    local path rel

    if [[ ! -d "${source_bunny_dir}" ]]; then
        printf 'ERROR: Expected source directory missing: %s\n' \
            "${source_bunny_dir}" >&2
        return 1
    fi

    while IFS= read -r -d '' path; do
        rel="roles/bunny_cdn/${path#"${source_bunny_dir}/"}"
        bunny_files+=("${rel}")
    done < <(
        find "${source_bunny_dir}" -type f -print0 |
            LC_ALL=C sort --zero-terminated
    )

    if (( ${#bunny_files[@]} == 0 )); then
        printf 'ERROR: No shared files found under %s\n' \
            "${source_bunny_dir}" >&2
        return 1
    fi

    discovered=(
        "${bunny_files[@]}"
        "roles/nginx/handlers/main.yml"
        "roles/nginx/templates/vhost.conf"
    )

    SHARED_FILES=()
    while IFS= read -r -d '' rel; do
        SHARED_FILES+=("${rel}")
    done < <(
        printf '%s\0' "${discovered[@]}" | LC_ALL=C sort --zero-terminated
    )

    for rel in "${SHARED_FILES[@]}"; do
        if [[ ! -f "${REPO_ROOT}/${rel}" ]]; then
            printf 'ERROR: Expected source file missing: %s\n' \
                "${REPO_ROOT}/${rel}" >&2
            return 1
        fi
    done
}

usage() {
    cat <<'EOF'
Usage: sync-probable-doodle.sh [options]

Check parity of shared NGINX and Bunny CDN files against a local
probable-doodle checkout (default: ../probable-doodle), list the resolved
shared files, or copy them into the target checkout.

Options:
  --check                           Check parity and print unified diffs (default)
  --sync                            Copy shared files into the target checkout
  --list                            Print the resolved shared file list and exit
  --github-annotations=warning|error
                                    Emit per-file GitHub Actions annotations in
                                    --check mode
  -f, --force                       Allow --sync to overwrite a dirty git working tree
  --target DIR                      Path to the probable-doodle checkout
                                    (default: ../probable-doodle relative to this repo)
  -h, --help                        Show this help message and exit

Exit codes:
  0  All shared files match (or were listed/synced cleanly)
  1  Drift detected, missing target/file, or dirty working tree without --force
  2  Invalid command-line arguments
EOF
}

mode=""
force=0
github_annotations=""
target_specified=0
target_dir="${REPO_ROOT}/../probable-doodle"

while (( $# > 0 )); do
    case "${1}" in
        -h|--help)
            if (( $# != 1 )) || [[ -n "${mode}" ]] || (( force != 0 )) ||
                [[ -n "${github_annotations}" ]] || (( target_specified != 0 )); then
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
                printf 'ERROR: --check, --sync, and --list cannot be combined\n' >&2
                usage >&2
                exit 2
            fi
            mode="check"
            shift
            ;;
        --sync)
            if [[ -n "${mode}" && "${mode}" != "sync" ]]; then
                printf 'ERROR: --check, --sync, and --list cannot be combined\n' >&2
                usage >&2
                exit 2
            fi
            mode="sync"
            shift
            ;;
        --list)
            if [[ -n "${mode}" && "${mode}" != "list" ]]; then
                printf 'ERROR: --check, --sync, and --list cannot be combined\n' >&2
                usage >&2
                exit 2
            fi
            mode="list"
            shift
            ;;
        --github-annotations)
            if (( $# < 2 )) || [[ -z "${2}" ]]; then
                printf 'ERROR: --github-annotations requires warning or error\n' >&2
                usage >&2
                exit 2
            fi
            github_annotations="${2}"
            shift 2
            ;;
        --github-annotations=*)
            github_annotations="${1#--github-annotations=}"
            if [[ -z "${github_annotations}" ]]; then
                printf 'ERROR: --github-annotations requires warning or error\n' >&2
                usage >&2
                exit 2
            fi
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
            target_specified=1
            shift 2
            ;;
        --target=*)
            target_dir="${1#--target=}"
            if [[ -z "${target_dir}" ]]; then
                printf 'ERROR: --target requires a non-empty directory path\n' >&2
                usage >&2
                exit 2
            fi
            target_specified=1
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

if [[ -n "${github_annotations}" &&
    "${github_annotations}" != "warning" &&
    "${github_annotations}" != "error" ]]; then
    printf 'ERROR: Invalid --github-annotations value: %s (expected warning or error)\n' \
        "${github_annotations}" >&2
    usage >&2
    exit 2
fi

if [[ "${mode}" != "sync" && "${force}" -ne 0 ]]; then
    printf 'ERROR: --force is only valid with --sync\n' >&2
    usage >&2
    exit 2
fi

if [[ "${mode}" != "check" && -n "${github_annotations}" ]]; then
    printf 'ERROR: --github-annotations is only valid with --check\n' >&2
    usage >&2
    exit 2
fi

if [[ "${mode}" == "list" && "${target_specified}" -ne 0 ]]; then
    printf 'ERROR: --target cannot be combined with --list\n' >&2
    usage >&2
    exit 2
fi

discover_shared_files

if [[ "${mode}" == "list" ]]; then
    printf '%s\n' "${SHARED_FILES[@]}"
    exit 0
fi

if [[ ! -d "${target_dir}" ]]; then
    printf 'ERROR: Target directory does not exist: %s\n' "${target_dir}" >&2
    exit 1
fi

emit_annotation() {
    local rel="${1}"
    local message="${2}"
    if [[ -n "${github_annotations}" ]]; then
        printf '::%s file=%s::%s\n' "${github_annotations}" "${rel}" "${message}"
    fi
}

check_parity() {
    local -a drifted_files=()
    local -a extra_files=()
    local rel src dst

    for rel in "${SHARED_FILES[@]}"; do
        src="${REPO_ROOT}/${rel}"
        dst="${target_dir}/${rel}"
        if [[ ! -f "${dst}" ]]; then
            printf 'MISSING in target: %s\n' "${rel}"
            emit_annotation "${rel}" "${rel} is missing in target"
            drifted_files+=("${rel}")
        elif ! diff -u \
            --label "solid-octo-couscous/${rel}" \
            --label "probable-doodle/${rel}" \
            -- "${src}" "${dst}"; then
            emit_annotation "${rel}" "${rel} differs from target"
            drifted_files+=("${rel}")
        fi
    done

    local target_bunny_dir="${target_dir}/roles/bunny_cdn"
    if [[ -d "${target_bunny_dir}" ]]; then
        local target_path target_rel
        while IFS= read -r -d '' target_path; do
            target_rel="roles/bunny_cdn/${target_path#"${target_bunny_dir}/"}"
            if [[ ! -f "${REPO_ROOT}/${target_rel}" ]]; then
                printf 'EXTRA in target: %s\n' "${target_rel}"
                emit_annotation \
                    "${target_rel}" \
                    "Unexpected extra file in target: ${target_rel}"
                extra_files+=("${target_rel}")
            fi
        done < <(
            find "${target_bunny_dir}" -type f -print0 |
                LC_ALL=C sort --zero-terminated
        )
    fi

    if (( ${#drifted_files[@]} > 0 || ${#extra_files[@]} > 0 )); then
        if (( ${#drifted_files[@]} > 0 )); then
            printf '\nFound %d drifted file(s) out of %d shared files:\n' \
                "${#drifted_files[@]}" "${#SHARED_FILES[@]}" >&2
            for rel in "${drifted_files[@]}"; do
                printf '  - %s\n' "${rel}" >&2
            done
        fi
        if (( ${#extra_files[@]} > 0 )); then
            printf '\nFound %d unexpected extra file(s) in %s/roles/bunny_cdn:\n' \
                "${#extra_files[@]}" "${target_dir}" >&2
            for rel in "${extra_files[@]}"; do
                printf '  - %s\n' "${rel}" >&2
            done
        fi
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
