#!/usr/bin/env bash
set -euo pipefail

source_dir=$(cd -- "${1:?Usage: lock-runtime.sh SOURCE_DIRECTORY}" && pwd)
mise_image=$(awk '$1 == "FROM" && $2 ~ /^ghcr[.]io\/jdx\/mise:/ {print $2; exit}' "$source_dir/Dockerfile")
if [[ $mise_image != ghcr.io/jdx/mise:* ]]; then
  printf 'Cannot find the upstream mise build image in Dockerfile\n' >&2
  exit 1
fi

docker run --rm --name cattr-arm64-lock --label created-by=claude-pm \
  --platform linux/arm64 --user "$(id -u):$(id -g)" \
  --env HOME=/tmp/cattr-mise \
  --env MISE_DATA_DIR=/tmp/cattr-mise/data \
  --env MISE_CONFIG_DIR=/tmp/cattr-mise/config \
  --env MISE_CACHE_DIR=/tmp/cattr-mise/cache \
  --env GITHUB_TOKEN \
  --mount "type=bind,source=$source_dir,target=/work" --workdir /work \
  --entrypoint sh "$mise_image" -ec \
  'mkdir -p "$HOME"; mise trust --all; mise -E container lock --platform linux-arm64,linux-x64'
