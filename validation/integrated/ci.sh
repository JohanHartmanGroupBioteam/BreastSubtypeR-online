#!/usr/bin/env bash
set -euo pipefail
umask 077
private=${BSR_PRIVATE:?}
tag=bsr-integration:ba1e04e
builder=bsr-ci-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}
test "$private" = "/dev/shm/bsr-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
case "${1:?}" in
stage)
    mkdir -m 700 "$private" "$private/obs"
    printf '%s' "$CANDIDATE_INPUT" | base64 --decode > "$private/candidate.bundle"
    if [[ "${CANDIDATE_PHASE:-full}" != sessions ]]; then
        printf '%s' "$OBSERVER_INPUT" | base64 --decode > "$private/obs.tgz"
        echo "${OBSERVER_SHA:?}  $private/obs.tgz" | sha256sum --check --status
        tar -xzf "$private/obs.tgz" -C "$private/obs"
        rm -- "$private/obs.tgz"
    fi
    unset CANDIDATE_INPUT OBSERVER_INPUT
    TMPDIR="$private" python3 -B validation/integrated/source.py "$private/candidate.bundle" "$private/input" > "$private/source.log" 2>&1
    rm -- "$private/candidate.bundle"
    echo "PASS verified candidate commit, tree and transferred inputs"
    ;;
build)
    docker buildx create --name "$builder" --driver docker-container >/dev/null
    if ! docker buildx build --builder "$builder" --platform linux/amd64 --load --no-cache \
        --provenance=false --sbom=false --secret "id=candidate_delta,src=$private/input/overlay.tar" \
        --label "org.opencontainers.image.revision=$GITHUB_SHA" -t "$tag" . >"$private/build.log" 2>&1; then
        python3 - "$private/build.log" <<'PY'
import sys,re
s=open(sys.argv[1],errors="replace").read()
for key in ("401 Unauthorized","403 Forbidden","404 Not Found","certificate","timed out","out of memory","No space left","checksum","hashes did NOT match","not found","failed to solve","R CMD INSTALL","configuration failed"):
    if key.lower() in s.lower():print("Build diagnostic:",key)
PY
        exit 1
    fi
    rm -- "$private/input/overlay.tar" "$private/build.log"
    docker buildx rm "$builder" >/dev/null
    docker image inspect -f 'IMAGE {{.Id}} {{.Size}} {{.Os}}/{{.Architecture}} uid={{.Config.User}}' "$tag"
    docker run --rm --name bsr-candidate-inventory --network=none --cpus=2 --memory=4000000000 --memory-swap=4000000000 "$tag" sh -ec '
        test "$(id -u)" = 999
        test ! -w /opt/bsr/library/BreastSubtypeR
        test ! -e /run/secrets/candidate_delta
        test ! -e /candidate
        test -z "$(find /opt/bsr /srv/breastsubtyper -name "*.bundle" -o -name .git -o -name overlay.tar)"
        cd /opt/bsr/library/BreastSubtypeR
        sha256sum --quiet -c /opt/bsr/spec/assets.sha256
        Rscript --vanilla /opt/bsr/spec/verify.R
        Rscript --vanilla -e "stopifnot(is.function(BreastSubtypeR::iBreastSubtypeR))"
        awk -F "\t" '\''$3=="/opt/bsr/library" {print "INSTALLED", $1, $2}'\'' /opt/bsr/provenance/installed-r.tsv
        cat /opt/bsr/provenance/shiny-server-version
        awk -F "\t" '\''{print "OS_PACKAGE",$1,$2}'\'' /opt/bsr/provenance/os-packages.tsv
    '
    ;;
tools)
    npm ci --prefix validation --ignore-scripts --no-audit --no-fund >/dev/null
    /usr/bin/python3 -m venv "$RUNNER_TEMP/bsr-observer"
    "$RUNNER_TEMP/bsr-observer/bin/python" -m pip install --disable-pip-version-check --no-cache-dir --only-binary=:all: --require-hashes -q -r validation/integrated/browser-requirements.txt
    google-chrome --version
    ;;
workloads)
    umask 022
    TMPDIR="$private" BENCH_PHASE=workloads timeout --kill-after=10s 70m python3 -u validation/synthetic/run.py "$tag"
    ;;
focus)
    umask 022
    timeout --kill-after=10s 60m python3 -u validation/integrated/focus.py "$tag" "$private/obs" "$RUNNER_TEMP/bsr-observer/bin/python"
    ;;
cleanup)
    for id in $(docker ps -aq --filter name='^/bsr-candidate-' --filter name='^/bsr-synth-'); do docker rm -f "$id" >/dev/null; done
    if docker image inspect "$tag" >/dev/null 2>&1; then docker image rm -f "$tag" >/dev/null; fi
    if docker buildx inspect "$builder" >/dev/null 2>&1; then docker buildx rm "$builder" >/dev/null; fi
    sudo -n rm -rf -- "$private"
    test ! -e "$private"
    ! docker image inspect "$tag" >/dev/null 2>&1 || exit 1
    test -z "$(docker ps -aq --filter name='^/bsr-candidate-' --filter name='^/bsr-synth-')"
    test -z "$(docker volume ls -q --filter "name=buildx_buildkit_${builder}")"
    echo "PASS private transfer scratch, candidate containers, local image and dedicated builder cache removed"
    ;;
*) exit 2 ;;
esac
