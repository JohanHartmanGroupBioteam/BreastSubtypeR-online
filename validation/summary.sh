#!/usr/bin/env bash
set -euo pipefail
result=${1:?supply the evidence directory}
printf '### Installed application validation\n\n'
printf 'Deployment commit: `%s`\n\n' "${GITHUB_SHA:-local}"
printf 'Source lock SHA-256: `%s`\n\n' "$(sha256sum deps/sources.tsv | cut -d' ' -f1)"
if [[ -f "$result/installed-r.tsv" ]]; then
    awk -F '\t' '$1 == "base" || $1 == "BiocVersion" || $1 == "BreastSubtypeR" || $1 == "shiny" {print $1, $2}' "$result/installed-r.tsv"
fi
for item in image.txt startup.txt browser-version.txt shiny-server-version browser.txt parity.txt; do
    if [[ -f "$result/$item" ]]; then
        printf '\n**%s**\n\n```text\n' "$item"
        cat "$result/$item"
        printf '\n```\n'
    fi
done
python3 - "$result" <<'PY'
import json, pathlib, sys
for when in ("before", "after"):
    f = pathlib.Path(sys.argv[1]) / (when + ".json")
    if f.exists():
        doc = json.loads(f.read_text())
        print(when, doc["gate"]["status"], "CPU quota", doc["gate"].get("min_cpu_quota_equivalent"),
              "RAM bytes", doc["gate"].get("min_memory_bytes"))
        for h in doc["hierarchy"]:
            if h["version"] == "cgroup2":
                for level in h["levels"]:
                    c = level["controls"]
                    print("  ", level["path"], "cpu", c.get("cpu.max"), "RAM", c.get("memory.max"),
                          "swap", c.get("memory.swap.max"), "peak", c.get("memory.peak"))
                print("  OOM events", doc["oom_events"])
PY
