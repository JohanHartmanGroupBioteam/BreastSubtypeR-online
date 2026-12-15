#!/usr/bin/env bash
set -euo pipefail
[[ $(id -u) == 1000 && $(id -g) == 1000 ]]
(sleep .05; exit 7) & pid=$!
status=0
wait -n -p actual "$pid" || status=$?
[[ $actual == "$pid" && $status == 7 ]]
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT

# Source the replacements in the supervisor shell. Test execution must not
# depend on an executable tmpfs or on the child shell retaining a modified PATH.
cat >"$work/children" <<'STUBS'
stub_child() {
    printf '%s\n' "$1" >>"$STUB_ROLES"
    if [[ $1 == "$STUB_FAIL" ]]; then
        sleep .07 9>&-
        return "$STUB_EXIT"
    fi
    exec sleep 40
}
Rscript() { stub_child worker; }
caddy() { stub_child gateway; }
curl() { sleep .2 9>&-; }
STUBS

for role in worker gateway; do
    status=23
    label='R worker'
    if [[ $role == gateway ]]; then status=17; label=gateway; fi
    : >"$work/roles"
    observed=0
    STUB_ROLES="$work/roles" STUB_FAIL="$role" STUB_EXIT="$status" BSR_HOSTED_PROFILE=example-only \
        timeout --kill-after=2s 10s bash -c 'source "$1"; shift; source /opt/bsr/hosted/start.sh' \
        stub "$work/children" >"$work/output" 2>&1 || observed=$?
    grep -Fxq "$role" "$work/roles" || { echo "FAIL intended stub was not invoked"; exit 1; }
    [[ $observed == "$status" ]] || { echo "FAIL $role stub expected $status observed $observed"; exit 1; }
    grep -Fxq "Hosted $label startup failure (status $status)." "$work/output"
    [[ ! -e /tmp/bsr-hosted/worker ]]
    echo "PASS $role startup $status"
done
echo "PASS pinned wait PID/status and startup cleanup"
