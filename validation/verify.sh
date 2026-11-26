#!/usr/bin/env bash
# Run from the deployment repository root on a native Linux Docker host.
set -euo pipefail
image=${1:?supply a locally built image}
result=${2:?supply an empty evidence directory}
mkdir -p "$result"
result=$(realpath "$result")
test -z "$(ls -A "$result")"
work=$(mktemp -d)
container=
api_name="bsr-parity-$(basename "$work" | tr '[:upper:]' '[:lower:]')"
cleanup() {
    docker rm -f "$api_name" >/dev/null 2>&1 || true
    if [[ -n "$container" ]]; then docker rm -f "$container" >/dev/null || true; fi
    rm -rf -- "$work"
}
trap cleanup EXIT
export BSR_TEST_DIR="$work"
export BSR_CHROMIUM="${BSR_CHROMIUM:-$(command -v google-chrome || command -v chromium)}"
test -x "$BSR_CHROMIUM"
"$BSR_CHROMIUM" --version | tee "$result/browser-version.txt"
npm ci --prefix validation --ignore-scripts --no-audit --no-fund >/dev/null
pin=$(tail -n 1 deps/package.tsv | cut -f3)
test "$(docker image inspect -f '{{.Os}}/{{.Architecture}}' "$image")" = linux/amd64
test "$(docker image inspect -f '{{index .Config.Labels "org.breastsubtyper.package.revision"}}' "$image")" = "$pin"
docker image inspect --format 'image_id={{.Id}} bytes={{.Size}} user={{.Config.User}}' "$image" | tee "$result/image.txt"
limits=(--cpus=2 --memory=4000000000 --memory-swap=4000000000)
docker run --rm --pull=never --network=none "${limits[@]}" "$image" sh -ec '
    test "$(id -u)" = 999
    test ! -w /opt/bsr/library/BreastSubtypeR
    test ! -w /srv/breastsubtyper/app.R
    test "$(ls -A /srv/breastsubtyper)" = app.R
    test -z "$(find /opt/bsr /srv/breastsubtyper \( -name .git -o -name .env -o -name .Renviron -o -name .npmrc -o -name id_rsa \) -print -quit)"
    cd /opt/bsr/library/BreastSubtypeR
    sha256sum -c /opt/bsr/spec/assets.sha256
    Rscript --vanilla /opt/bsr/spec/verify.R
    cat /opt/bsr/provenance/shiny-server-version
' > "$result/offline-runtime.txt"
start=$(date +%s%N)
container=$(docker run --detach --pull=never "${limits[@]}" -p 127.0.0.1:3838:3838 "$image")
export BSR_SERVER_CONTAINER="$container"
python3 validation/cgroups.py "$container" "$result/before.json"
timeout 150s bash -c 'until curl -fsS --max-time 12 http://127.0.0.1:3838/ -o "$1" 2>/dev/null && grep -q "iBreastSubtypeR" "$1"; do sleep 1; done' _ "$work/page.html"
finish=$(date +%s%N)
echo "first_app_html_ms=$(( (finish-start)/1000000 ))" | tee "$result/startup.txt"
# A second request exercises replacement of CSS attachments in the running worker.
curl --fail --silent --show-error --max-time 20 http://127.0.0.1:3838/ -o "$work/second.html"
grep -q "iBreastSubtypeR" "$work/second.html"
echo "PASS successive Shiny page requests"
# Record browser-ready timing separately from the wait for first application HTML.
docker cp "$container:/opt/bsr/provenance/." "$result/"
mkdir "$work/tcga"
for suffix in GEX_RawCounts anno clinical; do
    file="TCGABRCAsub_${suffix}.txt"
    docker cp "$container:/opt/bsr/library/BreastSubtypeR/RshinyTest/$file" "$work/tcga/$file"
done
browser_status=0
timeout --kill-after=10s 15m node validation/browser.cjs | tee "$result/browser.txt" || browser_status=$?
python3 validation/cgroups.py "$container" "$result/after.json"
if [[ $browser_status -ne 0 ]]; then
    # Retain only error classes and initialization diagnostics, never sample data or downloads.
    docker logs "$container" 2>&1 | grep -Ei 'error|warning|exited|permission denied' | tail -12 || true
    docker exec "$container" sh -c 'find /var/log/shiny-server -type f -name "*.log" -exec grep -Eh "^(Error|Warning: Error|Execution halted|.*Permission denied)" {} + | tail -12' || true
    exit "$browser_status"
fi
docker rm -f "$container" >/dev/null
container=
# Offline, separate cgroup for the direct API. Sample records and TSV bodies stay in scratch.
# Match the observer UID for private scratch reads. The server above uses UID 999.
timeout --kill-after=10s 10m docker run --rm --name "$api_name" --pull=never --network=none "${limits[@]}" \
    --user "$(id -u):$(id -g)" --env HOME=/tmp \
    --mount "type=bind,src=$work,dst=/evidence,readonly" \
    --mount "type=bind,src=$(realpath validation/parity.R),dst=/tmp/parity.R,readonly" \
    "$image" Rscript --vanilla /tmp/parity.R /evidence > "$work/parity.log" 2>&1 || {
        echo 'FAIL: fresh direct API or export comparison; browser exports withheld.' >&2
        grep -E '^Error' "$work/parity.log" | head -1 >&2 || true
        exit 1
    }
grep '^PASS ' "$work/parity.log" | tee "$result/parity.txt"
test "$(wc -l < "$result/parity.txt")" -eq 4
echo 'PASS: constrained installed-app prototype validation'
