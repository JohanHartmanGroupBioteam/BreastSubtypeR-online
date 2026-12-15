#!/usr/bin/env bash
set -euo pipefail
umask 077
fail() { printf '%s\n' "$2" >&2; exit "$1"; }
[[ $# == 0 && ${BSR_HOSTED_PROFILE:-} == example-only && ${BSR_MAX_ITERATIONS-100} == 100 ]] ||
    fail 64 "Invalid hosted configuration. Select the example-only profile with a ceiling of 100."
[[ $(id -u) == 1000 && $(id -g) == 1000 ]] || fail 64 "Invalid hosted runtime UID or GID."
state=/tmp/bsr-hosted
{ mkdir -m 700 -p "$state" && [[ -O "$state" && ! -L "$state" && $(stat -c %a "$state") == 700 && ! -L "$state/instance.lock" ]]; } 2>/dev/null ||
    fail 73 "Private workspace initialization failed."
scratch_available() {
    local blocks inodes
    read -r blocks inodes < <(stat -f -c '%a %d' "$state" 2>/dev/null) &&
        (( blocks > 0 && inodes > 0 ))
}
scratch_available || fail 73 "Hosted scratch allocation exhausted or unavailable."
{ exec 9>"$state/instance.lock"; } 2>/dev/null || fail 73 "Private workspace lock unavailable."
flock -n 9 || fail 73 "Private workspace already in use."
{ rm -rf -- "$state/worker" && mkdir -m 700 "$state/worker"; } 2>/dev/null ||
    fail 73 "Private worker workspace initialization failed."
export HOME="$state/worker" TMPDIR="$state/worker" XDG_RUNTIME_DIR="$state/worker"
export XDG_CONFIG_HOME="$HOME/config" XDG_DATA_HOME="$HOME/data" XDG_CACHE_HOME="$HOME/cache" XDG_STATE_HOME="$HOME/state"
worker= gateway= guard= probe= phase=startup
cleanup() {
    trap - EXIT TERM INT
    local pid
    for pid in $(jobs -pr); do kill -TERM "$pid" 2>/dev/null || true; done
    for _ in {1..50}; do [[ -z $(jobs -pr) ]] && break; sleep .1; done
    for pid in $(jobs -pr); do kill -KILL "$pid" 2>/dev/null || true; done
    wait || true
    rm -rf -- "$state/worker" 2>/dev/null || echo "Private workspace cleanup failed." >&2
}
trap cleanup EXIT
trap 'echo "Hosted shutdown requested."; exit 0' TERM INT
wait_child() {
    local rc=0 ended=
    wait -n -p ended "$@" 2>/dev/null || rc=$?
    if [[ -n "$probe" && ${ended:-} == "$probe" ]]; then
        probe=
        (( rc == 0 )) || fail 69 "Hosted readiness deadline exceeded."
        return
    fi
    local role=supervisor
    if [[ -n "$worker" && ${ended:-} == "$worker" ]]; then role="R worker"; fi
    if [[ -n "$gateway" && ${ended:-} == "$gateway" ]]; then role=gateway; fi
    if [[ -n "$guard" && ${ended:-} == "$guard" ]]; then role="scratch monitor"; fi
    printf 'Hosted %s %s failure (status %d).\n' "$role" "$phase" "$rc" >&2
    scratch_available || echo "Hosted scratch allocation exhausted or unavailable." >&2
    if (( rc == 0 )); then exit 1; fi
    exit "$rc"
}
probe_http() {
    local port=$1
    for _ in {1..90}; do
        if curl --noproxy '*' -fsS --max-time 1 -o /dev/null "http://127.0.0.1:$port/" 2>/dev/null; then return 0; fi
        sleep .5
    done
    return 1
}
read -r revision < /opt/bsr/spec/deployment-revision
read -r package_revision < <(tail -1 /opt/bsr/spec/package.tsv | cut -f3)
[[ $revision =~ ^[a-f0-9]{40}$ && $package_revision =~ ^[a-f0-9]{40}$ ]] || fail 64 "Invalid hosted provenance."
printf 'Hosted startup package=%s deployment=%s uid=%s gid=%s.\n' "$package_revision" "$revision" "$(id -u)" "$(id -g)"
echo "Hosted worker starting."
Rscript --vanilla -e 'source("/opt/bsr/hosted/worker.R"); run_pilot_worker("/srv/breastsubtyper")' >/dev/null 2>&1 &
worker=$!
/usr/bin/python3 -I -B /opt/bsr/hosted/watch-scratch.py "$worker" &
guard=$!
probe_http 3839 & probe=$!
wait_child "$worker" "$guard" "$probe"
export BSR_BIND=0.0.0.0
caddy run --config /opt/bsr/hosted/Caddyfile --adapter caddyfile >/dev/null 2>&1 &
gateway=$!
probe_http 3838 & probe=$!
wait_child "$worker" "$gateway" "$guard" "$probe"
phase=runtime
echo "Hosted gateway ready."
wait_child "$worker" "$gateway" "$guard"
