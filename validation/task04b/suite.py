"""Run every accepted 04B stage on one imported ID and require its affirmative evidence."""
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
STAGES = ("guard", "inventory", "shell", "lifecycle", "gateway", "metadata", "science", "pressure")

def require(ok, message):
    if not ok:
        raise ValueError(message)

def verify(stages, identity, source):
    expected = json.loads((HERE/"expected.json").read_text())
    require(set(stages) == set(expected) == set(STAGES), "Missing or unexpected contract stage")
    for stage in STAGES:
        verify_stage(stage, stages[stage], expected[stage], identity, source)
    return True


def verify_stage(stage, rows, criteria_rows, identity, source):
    remaining = list(rows)
    for criteria in criteria_rows:
        for i, row in enumerate(remaining):
            if all(k in row and json.dumps(row[k], sort_keys=True) == json.dumps(v, sort_keys=True)
                   for k, v in criteria.items()):
                remaining.pop(i)
                break
        else:
            raise ValueError(f"Missing or unsuccessful {stage} evidence for {criteria['check']}")
    require(not remaining, f"Unexpected or duplicate evidence in {stage}")
    for row in rows:
        name = row["check"]
        if name == "image-identity":
            require(row["id"] == identity["config_digest"] and row["deployment"] == source["deployment"]
                    and row["bytes"] > 0, "Test target or deployment differs")
        elif name.startswith("user-and-system-bits-"):
            groups = row["group_writables"]
            require(groups and "1000" not in groups and all(v > 0 for v in groups.values()),
                    "Missing ownership inventory or group-writable runtime")
        elif name == "kernel-mounts":
            require("rw" in row["root_options"] and set(row["supplementary_groups"]) <= {1000},
                    "Incorrect root filesystem or supplementary groups")
        elif name == "service-listeners":
            services = row["listeners"]
            workers = [s for s in services if s.endswith(":0EFF")]
            require(workers == ["0100007F:0EFF"] and any(s.endswith(":0EFE") and int(s.split(":")[0],16) == 0
                    for s in services), "Incorrect worker or gateway listener")
        elif name == "chart-contract":
            quota, period = map(int, row["cpu"].split())
            require(period > 0 and quota == 2*period and 3_999_934_464 <= int(row["memory"]) <= 4_000_065_535,
                    "Expected effective 2 CPU / 4 GB profile")
        elif name == "websocket-refused-declaration":
            require(0 <= row["after_entries"] <= row["before_entries"], "Unexpected allocation in refusal control")
        elif name == "retired-download":
            require(row["status"] in ("404", "410", "500"), "Retired download accessible")
        elif name in ("child-recovery", "normal-term"):
            require(0 < row["seconds"] < 30, "Shutdown outside grace period")
        elif name == "legitimate-scratch":
            require(all(len(row[k]) == 2 and all(n >= 0 for n in row[k]) for k in ("baseline","end","peak")),
                    "Missing scratch observations")
            require(0 < row["peak"][0] <= 64*1024**2 and 0 < row["peak"][1] <= 4096, "Invalid normal-use sample")
        elif name == "scratch-trip":
            require(len(row["baseline"]) == 2 and isinstance(row["writer_status"], int)
                    and row["partial_bytes"] >= 0 and row["partial_entries"] > 0, "Missing pressure observation")
            crossed = row["partial_bytes"] > 64*1024**2 if row["resource"] == "bytes" else row["partial_entries"] == 4097
            require(crossed and 0 <= row["detection_from_command_start_s"] <= row["stop_from_command_start_s"] < 15,
                    "Missing resource excursion or timely shutdown")
        elif name == "exit-observed":
            require("Hosted gateway ready." in row["lifecycle"], "Incorrect start generation")

def fail(stage, reason, exit_code=None):
    # Only caller-selected constants and an integer reach the retained job summary.
    detail = f"Task 04B | {stage} | FAIL | {reason}"
    if type(exit_code) is int:
        detail += f" | exit {exit_code}"
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            print(detail, file=handle)
    raise ValueError(detail) from None


def main():
    require(__debug__ and not os.getenv("PYTHONOPTIMIZE"), "Assertions must be enabled")
    work = Path(os.environ["DISK"])
    require(not (work/"evidence.json").exists(), "Contract needs a fresh evidence directory")
    source = json.loads((work/"source.json").read_text())
    identity = json.loads((work/"identity.json").read_text())
    env = dict(os.environ, TESTED_CONFIG=identity["config_digest"], PACKAGE_SHA=source["package"],
               DEP_SHA=source["deployment"], PYTHONDONTWRITEBYTECODE="1")
    python = sys.executable
    observer = str(work/"venv/bin/python")
    commands = {"guard": [python, HERE/"guard-unit.py"], "inventory": [python, HERE/"inventory.py"],
                "shell": [python, HERE/"contract.py", "shell_and_guards"],
                "lifecycle": [python, HERE/"contract.py", "lifecycle"],
                "gateway": [python, HERE/"contract.py", "gateway"],
                "metadata": [observer, HERE/"meta-observe.py"],
                "science": [python, HERE/"contract.py", "scientific"],
                "pressure": [python, HERE/"contract.py", "pressure"]}
    expected = json.loads((HERE/"expected.json").read_text())
    stages = {}
    for stage in STAGES:
        print("Running", stage, flush=True)
        try:
            proc = subprocess.run(commands[stage], env=env, capture_output=True, text=True, timeout=2400)
            if proc.returncode:
                fail(stage, "nonzero exit", proc.returncode)
        except subprocess.TimeoutExpired:
            fail(stage, "timeout")
        except (OSError, UnicodeError):
            fail(stage, "process or encoding error")
        try:
            if stage == "guard":
                require("PASS synthetic no-follow and bounded resource pressure checks" in proc.stdout.splitlines(),
                        "Missing monitor control")
                rows = [{"check": "guard-unit", "status": "PASS"}]
            else:
                rows = [json.loads(line[9:]) for line in proc.stdout.splitlines() if line.startswith("EVIDENCE ")]
            require(rows, "Missing evidence")
            verify_stage(stage, rows, expected[stage], identity, source)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError, RecursionError):
            fail(stage, "invalid or incomplete evidence")
        stages[stage] = rows
    verify(stages, identity, source)
    (work/"evidence.json").write_text(json.dumps(stages, indent=2) + "\n", encoding="utf-8")
    print("PASS all eight contract stages and 49 required evidence records")

if __name__ == "__main__":
    main()
