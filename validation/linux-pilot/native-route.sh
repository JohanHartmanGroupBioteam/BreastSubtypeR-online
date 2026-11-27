#!/usr/bin/env bash
# Exercise an unsupported app-object launch with vanilla R in a network-isolated test container.
set -euo pipefail
root=$(mktemp -d)
pid=
trap 'if [[ -n "$pid" ]]; then kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; fi; rm -rf "$root"' EXIT
Rscript --vanilla -e 'p<-system.file("ShinyBreastSubtypeR",package="BreastSubtypeR"); shiny::runApp(shiny::shinyAppDir(p),host="127.0.0.1",port=3839L,launch.browser=FALSE)' >"$root/worker" 2>&1 &
pid=$!
for _ in {1..100}; do
    if ! kill -0 "$pid" 2>/dev/null; then grep -Fq "supervised gateway" "$root/worker"; exit; fi
    code=$(curl -s --max-time 1 -o "$root/body" -w '%{http_code}' http://127.0.0.1:3839/ || true)
    if [[ $code == 500 ]]; then
        ! grep -q 'load_example_step1' "$root/body"
        grep -Fq "supervised gateway" "$root/worker" "$root/body"
        exit
    fi
    if [[ $code == 200 ]]; then exit 1; fi
    sleep .1
done
exit 1
