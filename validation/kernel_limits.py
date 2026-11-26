"""Read the server cgroup and verify its effective CPU, memory and swap limits."""
import os
import re
from pathlib import Path

V2 = ("cpu.max", "cpu.stat", "cpuset.cpus.effective", "memory.max", "memory.high",
      "memory.current", "memory.peak", "memory.events", "memory.events.local",
      "memory.swap.max", "memory.swap.current", "cgroup.controllers", "cgroup.subtree_control")
V1 = {"cpu": ("cpu.cfs_quota_us", "cpu.cfs_period_us", "cpu.stat"),
      "memory": ("memory.limit_in_bytes", "memory.usage_in_bytes", "memory.max_usage_in_bytes",
                 "memory.memsw.limit_in_bytes", "memory.failcnt", "memory.oom_control", "memory.use_hierarchy"),
      "cpuset": ("cpuset.cpus", "cpuset.effective_cpus")}

def read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None

def unescape_mount(s):
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1),8)), s)

def cgroup_rows(pid):
    memberships = read(f"/proc/{pid}/cgroup")
    if memberships is None:
        return []
    mounts = read("/proc/self/mountinfo") or ""
    rows = []
    for member in memberships.splitlines():
        _, controls, cpath = member.split(":",2)
        for line in mounts.splitlines():
            left,right = line.split(" - ",1)
            fields = left.split()
            fs, _, superopts = right.split()[:3]
            if fs not in ("cgroup2","cgroup") or (fs=="cgroup2") != (controls==""):
                continue
            requested = set(controls.split(",")) & set(superopts.split(",")) & V1.keys()
            if fs=="cgroup" and not requested:
                continue
            root = Path(unescape_mount(fields[3]))
            mount = Path(unescape_mount(fields[4]))
            path = Path(cpath)
            if ".." in path.parts or not path.is_relative_to(root):
                continue
            leaf = mount / path.relative_to(root)
            if not leaf.is_dir():
                continue
            keys = V2 if fs=="cgroup2" else tuple(k for ctrl in sorted(requested) for k in V1[ctrl])
            levels = []
            node = leaf
            while True:
                vals = {k:read(node/k) for k in keys}
                levels.append({"path":str(node), "controls":{k:v for k,v in vals.items() if v is not None}})
                if node==mount:
                    break
                node = node.parent
            rows.append({"version":fs, "membership":cpath, "mount_root":str(root), "levels":levels})
    return rows

def check_v2(rows, affinity, cid):
    """Conservative checks on the visible branch, requiring positive PID-to-container identity."""
    hier = next((r for r in rows if r["version"]=="cgroup2" and cid in r["membership"]),None)
    if not hier:
        return {"status":"BLOCKED","reason":"no positively identified container v2 membership in observer's /proc; inspect delegated hierarchy or v1 equivalents"}
    levels = [l["controls"] for l in hier["levels"]]
    leaf = levels[0]
    page = os.sysconf("SC_PAGE_SIZE")
    if not all(k in leaf for k in ("cpu.max","memory.max","memory.current","memory.peak","memory.events","memory.swap.max","cpu.stat")):
        return {"status":"BLOCKED","reason":"required leaf limits or counters missing"}
    def quota(k):
        n,d=k.split()
        return float("inf") if n=="max" else int(n)/int(d)
    def limit(k):
        return float("inf") if k=="max" else int(k)
    # A true hierarchy root may omit controller knobs. Missing intermediate evidence is unresolved.
    if any(any(k not in x for k in ("cpu.max","memory.max","memory.swap.max")) for x in levels[:-1]):
        return {"status":"BLOCKED","reason":"missing intermediate controller readbacks"}
    caps=[quota(x["cpu.max"]) for x in levels if "cpu.max" in x]
    mem=[limit(x["memory.max"]) for x in levels if "memory.max" in x]
    sw=[limit(x["memory.swap.max"]) for x in levels if "memory.swap.max" in x]
    event_keys={line.split()[0] for line in leaf["memory.events"].splitlines()}
    mem_target=(4000000000//page)*page
    within=lambda x: mem_target<=x<=4000000000+page-1
    valid=(quota(leaf["cpu.max"])==2 and min(caps)==2 and len(affinity)>=2 and within(limit(leaf["memory.max"]))
           and within(min(mem)) and limit(leaf["memory.swap.max"])==0 and min(sw)==0 and {"oom","oom_kill"}<=event_keys)
    return {"status":"PASS" if valid else "FAIL", "scope":"visible v2 limits and counter availability only",
            "min_cpu_quota_equivalent":min(caps) if min(caps)!=float("inf") else "max",
            "min_memory_bytes":min(mem) if min(mem)!=float("inf") else "max",
            "permitted_cpus":affinity, "page_bytes":page,
            "qualification":"Get host/provider evidence for hidden ancestors and shared-parent headroom before benchmark acceptance."}
