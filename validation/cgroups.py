"""Record the actual server container from an observer on the Linux Docker host."""
import json
import os
import subprocess
import sys
from pathlib import Path
from kernel_limits import cgroup_rows, check_v2

name, output = sys.argv[1:3]
container = json.loads(subprocess.check_output(["docker", "inspect", name]))[0]
pid = container["State"]["Pid"]
rows = cgroup_rows(pid)
gate = check_v2(rows, sorted(os.sched_getaffinity(pid)), container["Id"])
branch = next((r for r in rows if r["version"] == "cgroup2" and
               container["Id"] in r["membership"]), None)
if branch and branch["mount_root"] != "/":
    gate = {"status": "BLOCKED", "reason": "observer sees only a delegated cgroup subtree"}
observer = cgroup_rows("self")
if any(container["Id"] in row["membership"] for row in observer):
    gate = {"status": "FAIL", "reason": "observer is in the measured container"}
events = {}
if branch:
    controls = branch["levels"][0]["controls"]
    events = dict(line.split() for line in controls.get("memory.events", "").splitlines())
record = {"gate": gate, "hierarchy": rows, "host_swap": Path("/proc/swaps").read_text(),
          "observer_memberships": [r["membership"] for r in observer], "oom_events": events}
Path(output).write_text(json.dumps(record, indent=2) + "\n")
print(json.dumps(gate))
if gate["status"] != "PASS":
    sys.exit(2)
if any(int(events[key]) for key in ("oom", "oom_kill")):
    sys.exit("OOM recorded in this new server cgroup")
