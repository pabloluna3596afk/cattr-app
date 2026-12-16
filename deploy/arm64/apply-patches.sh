#!/usr/bin/env bash
set -euo pipefail

source_dir=$(cd -- "${1:?Usage: apply-patches.sh SOURCE_DIRECTORY}" && pwd)
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
patch_dir=$(cd -- "$script_dir/../../patches/arm64" && pwd)
shopt -s nullglob
patches=("$patch_dir"/*.patch)
if ((${#patches[@]} == 0)); then
  printf 'No ARM64 patches found in %s\n' "$patch_dir" >&2
  exit 1
fi

for patch in "${patches[@]}"; do
  printf 'Checking %s\n' "$(basename -- "$patch")"
  if ! git -C "$source_dir" apply --check "$patch"; then
    printf '::error::ARM64 patch %s does not apply to this upstream version. No image will be published.\n' "$(basename -- "$patch")" >&2
    exit 1
  fi
  git -C "$source_dir" apply "$patch"
done
