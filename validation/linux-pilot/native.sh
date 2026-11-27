#!/usr/bin/env bash
set -euo pipefail
umask 022
suite="$DISK/native"
mkdir -p "$suite/archives" "$suite/lib" "$suite/plain" "$suite/tests"
cp "$PRIVATE/package/tests/testthat/"test-shiny-{hosted,calibration,example-selector,pilot-admission}.R "$suite/tests/"
while IFS=$'\t' read -r pkg version url sha; do
  curl -fsSL --retry 3 "$url" -o "$suite/archives/$pkg.tar.gz"
  echo "$sha  $suite/archives/$pkg.tar.gz" | sha256sum --check --status
done <validation/linux-pilot/test-library.tsv
common=(--rm --label "bsr03.job=$GITHUB_RUN_ID" --network=none --cpus=2 --memory=4000000000 --memory-swap=4000000000)
docker run "${common[@]}" --user "$(id -u):$(id -g)" -e HOME=/tmp -e R_LIBS_USER=/suite/lib \
  -v "$suite:/suite" -v "$PWD/validation/linux-pilot/test-library.tsv:/order:ro" -v "$PRIVATE/input:/input:ro" \
  --entrypoint bash bsr03:deployment -ec '
    while read -r pkg rest; do R CMD INSTALL --no-multiarch -l /suite/lib "/suite/archives/$pkg.tar.gz"; done < /order
    read -r expected < <(tail -1 /opt/bsr/spec/package.tsv | cut -f4)
    echo "$expected  /input/package.tar" | sha256sum --check --status
    tar -xf /input/package.tar -C /suite
    R CMD INSTALL --no-multiarch -l /suite/plain /suite/source
    for lib in /suite/plain /opt/bsr/library; do
      (cd "$lib/BreastSubtypeR" && sha256sum --quiet -c /opt/bsr/spec/assets.sha256)
    done
    test ! -e /suite/plain/BreastSubtypeR/HOSTED-ONLY
    test -f /opt/bsr/library/BreastSubtypeR/HOSTED-ONLY
  ' >"$DISK/test-lib.log" 2>&1 || { echo "FAIL test library or verified ordinary package install"; exit 1; }
for context in ordinary image; do
  docker run "${common[@]}" -e R_LIBS_USER=/suite/lib -e HOME=/tmp \
    -v "$suite:/suite:ro" -v "$PWD/validation/linux-pilot/native-check.R:/native-check.R:ro" \
    --entrypoint Rscript bsr03:deployment --vanilla /native-check.R "$context" >"$DISK/native-$context.log" 2>&1 || {
      echo "FAIL installed assertions $context"
      exit 1
    }
  grep -E '^ASSERTIONS [a-z]+ test-shiny-[a-z-]+\.R [0-9]+ *$|^PASS [0-9]+ (ordinary|image) assertions *$' "$DISK/native-$context.log"
done
