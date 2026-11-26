#!/usr/bin/env bash
# Fill DECODE_POLICY and DECODE_POLICY_HASH in a miner env file from the public releases manifest,
# and refuse a policy the chain does not allowlist for MODEL_HASH (decode-policy.mjs):
#   sudo ./decode-policy.sh miner.env && $C up -d
# Leave DECODE_POLICY empty to take the model's published policy; set DECODE_POLICY_HASH as well
# when the model allowlists several. A DECODE_POLICY you set yourself is kept and only checked.
# A policy that binds a serving profile also writes MAX_MODEL_LEN and MAX_NEW_TOKENS (appended when
# the env file has no such line): the profile fixes them and the backend refuses any other value.
set -euo pipefail
dir="$(cd "$(dirname "$0")" && pwd)"
CLI="${FLOP_CLI:-ghcr.io/flop-labs/flop-core/cli:stable}"
env_file="${1:-}"
[ -n "$env_file" ] && [ "$#" = 1 ] || { echo "usage: ./decode-policy.sh <miner env file>" >&2; exit 2; }
[ -f "$env_file" ] || { echo "no env file at $env_file" >&2; exit 2; }
for key in DECODE_POLICY DECODE_POLICY_HASH; do
  [ "$(grep -c "^$key=" "$env_file")" = 1 ] || { echo "$env_file: expected exactly one $key= line" >&2; exit 2; }
done
for key in MAX_MODEL_LEN MAX_NEW_TOKENS; do
  [ "$(grep -c "^$key=" "$env_file")" -le 1 ] || { echo "$env_file: expected at most one $key= line" >&2; exit 2; }
done
[ "$(id -u)" = 0 ] || { echo "run it as root: sudo ./decode-policy.sh $env_file" >&2; exit 2; }
lines="$(docker run --rm --network host -e FLOP_RPC -e RELEASES_URL \
  -v "$(realpath "$env_file"):/work/miner.env:ro" -v "$dir/decode-policy.mjs:/app/decode-policy.mjs:ro" \
  --entrypoint node "$CLI" /app/decode-policy.mjs /work/miner.env)"
[ -n "$lines" ] || exit 0
# Replace each printed KEY= line in place, appending a key the file lacks; mktemp's mode 600
# matches the env file's.
tmp="$(mktemp "$env_file.XXXXXX")"
LINES="$lines" awk '
  BEGIN {
    n = split(ENVIRON["LINES"], out, "\n")
    for (i = 1; i <= n; i++) { key = out[i]; sub(/=.*/, "", key); order[i] = key; line[key] = out[i] }
  }
  { key = $0; sub(/=.*/, "", key) }
  /^[A-Z0-9_]+=/ && (key in line) { print line[key]; done[key] = 1; next }
  { print }
  END { for (i = 1; i <= n; i++) if (!(order[i] in done)) print line[order[i]] }' "$env_file" > "$tmp"
mv "$tmp" "$env_file"
echo "$env_file: $(printf '%s\n' "$lines" | grep -v '^DECODE_POLICY=' | tr '\n' ' ')"
