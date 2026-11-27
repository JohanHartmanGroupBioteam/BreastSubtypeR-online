#!/usr/bin/env bash
set -euo pipefail
umask 022
testdir="$DISK/native"
mkdir -p "$testdir/archives" "$testdir/lib"
mkdir "$testdir/tests"
cp "$PRIVATE/package/tests/testthat/"test-shiny-{hosted,calibration,example-selector}.R "$testdir/tests/"
while IFS=$'\t' read -r pkg version url sha; do
  curl -fsSL --retry 3 "$url" -o "$testdir/archives/$pkg.tar.gz"
  echo "$sha  $testdir/archives/$pkg.tar.gz" | sha256sum --check --status
done <validation/linux-pilot/test-library.tsv
# The temporary test library is outside the release image. Only public archives
# and the locked runtime library are in scope for dependency installation.
docker run --rm --label "bsr03.job=$GITHUB_RUN_ID" --network=none --cpus=2 --memory=4000000000 --memory-swap=4000000000 --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$testdir:/suite" -v "$PWD/validation/linux-pilot/test-library.tsv:/order:ro" bsr03:deployment bash -ec '
  export R_LIBS_USER=/suite/lib
  while read -r pkg rest; do R CMD INSTALL --no-multiarch -l /suite/lib "/suite/archives/$pkg.tar.gz"; done < /order' >"$DISK/test-lib.log" 2>&1 || { echo "FAIL test-only library installation"; grep -oE '^ERROR: dependency .[A-Za-z0-9.]+.|^ERROR: compilation failed for package .[A-Za-z0-9.]+.' "$DISK/test-lib.log" || true; exit 1; }
docker run --rm --label "bsr03.job=$GITHUB_RUN_ID" --network=none --cpus=2 --memory=4000000000 --memory-swap=4000000000 -e R_LIBS_USER=/suite/lib -e HOME=/tmp \
  -v "$testdir/lib:/suite/lib:ro" -v "$testdir/tests:/tests:ro" -v "$PRIVATE/deployment/validation/hosted-native.R:/run-tests.R:ro" \
  bsr03:deployment Rscript --vanilla /run-tests.R /tests /opt/bsr/library >"$DISK/native.log" 2>&1 || { echo "FAIL installed-package assertions"; exit 1; }
python3 - "$DISK/native.log" <<'PY'
from pathlib import Path
import re,sys
s=Path(sys.argv[1]).read_text(errors="replace")
rows=re.findall(r"^\s*(test-shiny-[a-z-]+\.R)\s+(\d+)\s+0\s+0\s+FALSE\s*$",s,re.M)
assert len(rows)==5 and sum(int(n) for _,n in rows)==281
for name,n in rows:print("ASSERTIONS",name,n)
print("PASS 281 installed-package assertions")
PY
