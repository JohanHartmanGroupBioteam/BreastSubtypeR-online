"""Bounded Linux Docker compatibility checks; terminal output contains aggregate evidence only."""
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess as sp
import sys
import threading
import time
import traceback
from contextlib import contextmanager
from pathlib import Path

scratch = Path(os.environ["DISK"])
dep = Path(os.environ["GITHUB_WORKSPACE"])
tests = Path(__file__).resolve().parent
py = str(scratch / "venv/bin/python")
image = os.environ["TESTED_CONFIG"]
if not re.fullmatch(r"sha256:[0-9a-f]{64}", image) or not __debug__:
    raise RuntimeError("An immutable imported image ID and enabled assertions are required")
label = "bsr04.job=" + os.environ["GITHUB_RUN_ID"]
name = "bsr04-check"
base = "rocker/shiny@sha256:e1d27def9a616b1af71997f9e7fde05591328042ad10eebf118b460ffafe9a5b"
limits = ["--cpus=2","--memory=4000000000","--memory-swap=4000000000",
          "--user","1000:1000","--cap-drop","ALL","--security-opt","no-new-privileges"]
origin = "http://127.0.0.1:3838"
chrome = shutil.which("google-chrome")
last = "start"

def record(check, **fields):
    global last
    last = check
    print("EVIDENCE " + json.dumps(dict(check=check, **fields), separators=(",",":")),flush=True)

def run(*args, check=True, timeout=360):
    v = sp.run([str(s) for s in args], capture_output=True, timeout=timeout)
    if check and v.returncode:
        raise RuntimeError("bounded subprocess status " + str(v.returncode))
    return v

def text(*args, **kw):
    return run(*args,**kw).stdout.decode(errors="replace").strip()

def bind(src, dest):
    return ["--mount", f"type=bind,source={src},target={dest},readonly"]

def one(exe, *args, extra=(), **kw):
    return run("docker","run","--rm","--label",label,*limits,"--network","none",*extra,
               "--entrypoint",exe,image,*args,**kw)

def exec_in(*args, **kw):
    return text("docker","exec",name,*args,**kw)

def current_logs():
    started=text("docker","inspect","--format","{{.State.StartedAt}}",name)
    return run("docker","logs","--since",started,name)

def ready():
    run("python3",dep/"validation/wait-ready.py","--seconds","110",timeout=120)
    until = time.monotonic()+15
    while time.monotonic() < until:
        if b"Hosted gateway ready." in current_logs().stdout.splitlines(): return
        time.sleep(.2)
    raise TimeoutError("supervisor readiness log")

@contextmanager
def instance(extra=()):
    run("docker","run","--pull=never","-d","--name",name,"--label",label,*limits,
        "-p","127.0.0.1:3838:3838",*extra,"--entrypoint","/bin/sh",image,"-c","./start-script.sh;")
    try:
        ready()
        yield
    finally:
        run("docker","rm","-f",name,check=False)

def dirs_readable(folder):
    folder.chmod(0o755)
    for f in folder.iterdir():
        if f.is_file(): f.chmod(0o644)

def role_pids():
    return json.loads(exec_in("python3","-Ic", """import json,os
from pathlib import Path
pids=Path('/proc/1/task/1/children').read_text().split()
observed={}
for pid in pids:
    s=Path('/proc',pid,'cmdline').read_bytes()
    if b'watch-scratch.py' in s: observed['guard']=int(pid)
    elif b'run_pilot_worker' in s: observed['worker']=int(pid)
    elif b'/opt/bsr/hosted/Caddyfile' in s: observed['gateway']=int(pid)
print(json.dumps(observed))"""))

def root_audit():
    fact = json.loads(text("docker","inspect",name))[0]
    h=fact["HostConfig"]
    record("chart-outer",readonly=h["ReadonlyRootfs"],tmpfs=h.get("Tmpfs"),init=h.get("Init"),
           mounts=len(fact["Mounts"]),path=fact["Path"],args=fact["Args"],user=fact["Config"]["User"])
    assert h["ReadonlyRootfs"] is False and not h.get("Tmpfs") and not h.get("Init") and not fact["Mounts"]
    root_view=json.loads(exec_in("python3","-Ic","import os,json; from pathlib import Path; lines=Path('/proc/self/mountinfo').read_text().splitlines(); root=next(l.split() for l in lines if l.split()[4]=='/'); print(json.dumps([root[5].split(','),os.stat('/').st_dev==os.stat('/tmp/bsr-hosted').st_dev,os.getgroups()]))"))
    record("kernel-mounts",root_options=root_view[0],scratch_on_root=root_view[1],supplementary_groups=root_view[2])
    assert "rw" in root_view[0] and root_view[1] and set(root_view[2])<={1000}
    assert h["NanoCpus"]==2000000000 and h["Memory"]==h["MemorySwap"]==4000000000
    assert h["CapDrop"]==["ALL"] and any("no-new-privileges" in s for s in h["SecurityOpt"])
    assert fact["Config"]["User"]=="1000:1000" and fact["Path"]=="/bin/sh" and fact["Args"]==["-c","./start-script.sh;"]
    pid1=exec_in("sh","-c","tr '\\000' ' ' </proc/1/cmdline")
    roles=role_pids()
    record("namespace-init",pid1_is_supervisor=pid1.strip()=="/bin/bash /opt/bsr/hosted/start.sh",roles=sorted(roles))
    assert pid1.strip()=="/bin/bash /opt/bsr/hosted/start.sh"
    status=exec_in("cat","/proc/1/status")
    assert re.search(r"^NoNewPrivs:\s+1$",status,re.M) and re.search(r"^CapBnd:\s+0+$",status,re.M)
    assert re.search(r"^CapEff:\s+0+$",status,re.M)
    uidgid={k:[int(v) for v in re.search("^"+k+r":\s*([^\n]+)",status,re.M)[1].split()] for k in ("Uid","Gid")}
    assert all(set(values)=={1000} for values in uidgid.values()) and set(roles)=={"guard","worker","gateway"}
    sockets=exec_in("sh","-c","cat /proc/net/tcp /proc/net/tcp6")
    listens=[l.split()[1] for l in sockets.splitlines() if len(l.split())>3 and l.split()[3]=="0A"]
    service=[l for l in listens if l.endswith((":0EFF",":0EFE"))]
    record("service-listeners",listeners=service)
    assert "0100007F:0EFF" in service and all(l=="0100007F:0EFF" for l in service if l.endswith(":0EFF")) and any(l.endswith(":0EFE") and int(l.split(":")[0],16)==0 for l in service)
    ctxt=scratch/"cgroups.json"
    run("python3",dep/"validation/cgroups.py",name,ctxt)
    c=json.loads(ctxt.read_text())
    leaf=next(r["levels"][0] for r in c["hierarchy"] if r["version"]=="cgroup2" and fact["Id"] in r["membership"])
    control=leaf["controls"]
    record("chart-contract",pid1="bash supervisor",uidgid="1000:1000",cap_eff=0,no_new_privs=True,
           listeners=["3838 wildcard","3839 loopback"],roles=sorted(role_pids()),cpu=control["cpu.max"],
           memory=control["memory.max"],swap=control["memory.swap.max"],no_persistent_mount=True,root_readonly=False)
    r = exec_in("sh","-c","find / -xdev -path /tmp/bsr-hosted -prune -o ! -type l -writable -print 2>/dev/null; true")
    paths=r.splitlines()
    # Device nodes and kernel API mounts have separate semantics; check common data-bearing mounts explicitly.
    mounts=json.loads(exec_in("python3","-Ic","import json,os;print(json.dumps({p:os.access(p,os.W_OK) for p in ['/dev/shm','/dev/mqueue','/dev/pts','/proc/sys','/sys','/etc/hosts','/etc/hostname','/etc/resolv.conf']}))"))
    record("writable-root-layer",outside_private=len(paths),outside_paths=paths[:24],runtime_mount_writable=mounts)
    assert not paths
    for directory in ("/opt/bsr", "/srv/breastsubtyper","/usr/local/lib/R","/usr/lib/R","/usr/local/bin","/etc"):
        check=exec_in("sh","-c",'if test -e "$1"; then find "$1" -xdev ! -type l -writable -print -quit 2>/dev/null; fi; true',"test",directory)
        assert not check
    assert exec_in("stat","-c","%u:%g:%a","/opt/bsr/library/BreastSubtypeR/HOSTED-ONLY")=="0:0:444"
    assert exec_in("stat","-c","%u:%g:%a","/srv/breastsubtyper/start-script.sh")=="0:0:555"
    assert exec_in("stat","-c","%u:%g:%a","/tmp/bsr-hosted")=="1000:1000:700"
    logs=run("docker","logs",name)
    assert os.environ["DEP_SHA"].encode() in logs.stdout and os.environ["PACKAGE_SHA"].encode() in logs.stdout
    assert b"SYNTHETIC" not in logs.stdout+logs.stderr
    record("protected-files-and-startup-provenance",status="PASS")

def wait_exit(expected, marker, limit=30):
    start=time.monotonic()
    try:
        code=text("docker","wait",name,timeout=limit)
    except sp.TimeoutExpired:
        record("exit-deadline",expected=expected,alive=text("docker","inspect","-f","{{.State.Running}}",name)=="true")
        raise
    logs=current_logs()
    allowed=re.compile(r"Hosted (?:worker starting|gateway ready|shutdown requested|R worker remained stopped|"
                       r"(?:R worker|gateway|scratch monitor|supervisor) (?:startup|runtime) failure \(status [0-9]+\)|"
                       r"scratch (?:bytes|entries) budget exceeded)\.")
    messages=[s for s in (logs.stdout+logs.stderr).decode().splitlines() if allowed.fullmatch(s)]
    record("exit-observed",expected=expected,actual=int(code),lifecycle=messages)
    assert code==str(expected)
    assert marker in (logs.stdout+logs.stderr).decode().splitlines()
    assert b"SYNTHETIC" not in logs.stdout+logs.stderr
    return round(time.monotonic()-start,3)

def scratch_removed():
    copied=sp.run(["docker","cp",name+":/tmp/bsr-hosted/worker","-"],stdout=sp.DEVNULL,stderr=sp.PIPE,timeout=15)
    assert copied.returncode and any(s in copied.stderr.lower() for s in [b"could not find",b"no such file",b"not found"])
    assert b"Private workspace cleanup failed." not in run("docker","logs",name).stderr

def normal_lifecycle():
    with instance():
        root_audit()
        begin=time.monotonic()
        run("docker","kill","--signal","TERM",name)
        wait_exit(0,"Hosted shutdown requested.")
        duration=round(time.monotonic()-begin,3)
        assert duration<30
        scratch_removed()
        record("normal-term",exit=0,seconds=duration,scratch_removed=True)

def fail_child(role, signalname, expected, msg):
    with instance():
        target=role_pids()[role]
        begin=time.monotonic()
        run("docker","exec",name,"/bin/bash","-c",'kill -s "$1" "$2"',"signal-child",signalname,str(target))
        wait_exit(expected,msg)
        elapsed=round(time.monotonic()-begin,3)
        assert elapsed<30
        scratch_removed()
        record("child-recovery",role=role,signal=signalname,seconds=elapsed,exit=expected,scratch_removed=True)
        run("docker","start",name);ready()
        run("docker","kill","--signal","TERM",name)
        wait_exit(0,"Hosted shutdown requested.")
        scratch_removed()
        record("restart-after-failure",role=role,signal=signalname,status="PASS")

def lifecycle():
    cases=[("normal",normal_lifecycle,()),
           ("worker",fail_child,("worker","KILL",137,"Hosted R worker runtime failure (status 137).")),
           ("gateway",fail_child,("gateway","KILL",137,"Hosted gateway runtime failure (status 137).")),
           ("stopped",fail_child,("worker","STOP",75,"Hosted R worker remained stopped."))]
    failures=[]
    for case,func,arguments in cases:
        try:
            func(*arguments)
        except Exception as issue:
            trace=[f.lineno for f in traceback.extract_tb(issue.__traceback__) if Path(f.filename).parent==tests]
            record("lifecycle-case",case=case,status="FAIL",exception=type(issue).__name__,trace=trace)
            failures.append(case)
    assert not failures

def shell_and_guards():
    extra=bind(dep/"validation","/spec")+bind(tests/"native-route.sh","/native-route.sh")+bind(tests,"/checks")
    for script,args in [("/spec/profile-startup.R",["/opt/bsr/library","/srv/breastsubtyper/app.R"]),("/checks/shell.R",[])]:
        one("Rscript","--vanilla",script,*args,extra=extra)
    one("bash","/native-route.sh",extra=extra)
    stub=one("bash","/spec/supervisor-stubs.sh",extra=extra).stdout.splitlines()
    assert all(s in stub for s in (b"PASS worker startup 23", b"PASS gateway startup 17", b"PASS pinned wait PID/status and startup cleanup"))
    for value in ["","local","research-uploads"]:
        v=one("/bin/sh","-c","./start-script.sh;",extra=["-e","BSR_HOSTED_PROFILE="+value],check=False,timeout=10)
        assert v.returncode==64
    q=one("/bin/sh","-c","./start-script.sh;",extra=["-e","BSR_MAX_ITERATIONS=101"],check=False,timeout=10)
    assert q.returncode==64
    record("shell-and-guards",system_and_system2="PASS",child_startup_status=[23,17],profile_and_marker="PASS")

def measure():
    return json.loads(exec_in("python3","-I","-B","-c",
        "import os,runpy,json; m=runpy.run_path('/opt/bsr/hosted/watch-scratch.py'); fd=os.open(m['ROOT'],m['DIRECTORY']); print(json.dumps(m['measure'](fd)))"))

def scientific():
    peers=scratch/"peers";peers.mkdir()
    exports=scratch/"exports";exports.mkdir()
    peaks=[0,0]
    with instance():
        start=measure()
        stop=threading.Event()
        def sample():
            while not stop.is_set():
                try: b,n=measure()
                except Exception: break
                peaks[0]=max(peaks[0],b);peaks[1]=max(peaks[1],n)
                stop.wait(.5)
        thread=threading.Thread(target=sample);thread.start()
        try:
            pilot=run(py,dep/"validation/pilot-browser.py","--chrome",chrome,timeout=550)
            assert b"PASS independent browser remained empty after peer replacement and close" in pilot.stdout.splitlines()
            for line in pilot.stdout.decode().splitlines():
                if line.startswith("{"):
                    info=json.loads(line); assert set(info)=={"status","example","rows","columns","plots"}
                    record("example-production",**info)
                elif re.fullmatch(r"STALE_HTTP (404|410|500) no_attachment_or_table",line):
                    record("retired-download",status=line.split()[1])
            run(py,dep/"validation/integrated/two_sessions.py",origin,peers,chrome,timeout=600)
        finally:
            stop.set();thread.join()
        assert peaks[0]>0 and peaks[1]>0
        record("legitimate-scratch",baseline=start,peak=peaks,end=measure(),interval_s=.5,
               changed_outside=sum(1 for l in text("docker","diff",name).splitlines() if not re.fullmatch(r"[ACD] /tmp(?:/bsr-hosted(?:/.*)?)?",l)))
    dirs_readable(peers)
    parity=one("Rscript","--vanilla","/spec/session-parity.R",
        extra=bind(dep/"validation/integrated","/spec")+bind(peers,"/review/validation"),timeout=600)
    phases=[line.split()[3] for line in parity.stdout.decode().splitlines()
            if re.fullmatch(r"COMPARE candidate (norm|raw) \S+ SSP\.ROR PASS (100|102) 32\s*",line)]
    assert sorted(phases)==["concurrent-oslo","concurrent-tcga","other-after-close","other-after-replace"]
    record("two-sessions-direct-SSP.ROR",comparisons=len(phases))
    wrapper=scratch/"rng-app.R"
    wrapper.write_bytes(b'source("/checks/trace.R")\n'+(dep/"app.R").read_bytes())
    wrapper.chmod(0o644)
    with instance(bind(tests,"/checks")+bind(wrapper,"/srv/breastsubtyper/app.R")):
        run(py,tests/"science-smoke.py",exports,chrome,timeout=450)
        actual=exec_in("cat","/tmp/bsr-hosted/worker/calls").splitlines()
        assert any(l.strip()=="MAP 0 0 0 0" for l in actual) and any(l.strip()=="MAP 1 0 1 0" for l in actual)
        assert any(l.strip()=="AUTO_ITER 100" for l in actual)
        record("mapping-dispatch",raw=[False,True],impute=False,raw_length=True,auto_iterations=100)
    dirs_readable(exports)
    mounts=bind(tests,"/checks")+bind(exports,"/exports")+bind(dep/"validation","/spec")
    pam=one("Rscript","--vanilla","/checks/pam-smoke.R","/exports",extra=mounts,timeout=450).stdout.decode()
    exports_verified=re.findall(r"^PASS OSLO-(calls|full)\.tsv 102 rows [1-9]\d* columns\s*$",pam,re.M)
    assert sorted(exports_verified)==["calls","full"]
    record("direct-PAM50",example="OSLO",comparisons=len(exports_verified))
    auto=one("Rscript","--vanilla","/checks/auto-smoke.R",extra=mounts,timeout=450).stdout.decode()
    auto_verified=re.findall(r"^PARITY tcga auto 100 [1-9]\d*\s*$",auto,re.M)
    assert len(auto_verified)==1
    record("direct-AUTO",example="TCGA",comparisons=len(auto_verified))

def pressure():
    with instance():
        for kind in ("bytes","entries"):
            before=measure()
            # Bounded local writes only, no network traffic and no Shiny upload jobs.
            code=("import os; from pathlib import Path; w=Path('/tmp/bsr-hosted/worker'); "
                  "f=w/'pressure.bin'; fd=os.open(f,os.O_WRONLY|os.O_CREAT,0o600); "
                  "os.posix_fallocate(fd,0,65*1024**2); os.close(fd)" if kind=="bytes" else
                  "from pathlib import Path; w=Path('/tmp/bsr-hosted/worker/pressure');w.mkdir(); "
                  "[(w/str(i)).touch() for i in range(4160)]")
            begin=time.monotonic(); wall=time.time()
            made=run("docker","exec",name,"python3","-Ic",code,check=False)
            wait_exit(73,"Hosted scratch "+kind+" budget exceeded.")
            elapsed=round(time.monotonic()-begin,3)
            stamped=run("docker","logs","--timestamps",name)
            lines=(stamped.stdout+stamped.stderr).decode().splitlines()
            index=next(i for i,l in enumerate(lines) if l.endswith("Hosted scratch "+kind+" budget exceeded."))
            stamp=lines[index].split()[0]
            from datetime import datetime
            instant=datetime.fromisoformat(stamp.replace("Z","+00:00")).timestamp()
            obs=re.search(r"Hosted scratch observed bytes=(\d+) entries=(\d+)\.",lines[index+1])
            assert obs and (int(obs[1])>64*1024**2 if kind=="bytes" else int(obs[2])==4097)
            assert elapsed<15
            run("docker","start",name);ready()
            assert exec_in("sh","-c","test ! -e /tmp/bsr-hosted/worker/pressure && test ! -e /tmp/bsr-hosted/worker/pressure.bin && echo clean")=="clean"
            record("scratch-trip",resource=kind,baseline=before,proposed_write=65*1024**2 if kind=="bytes" else 4160,
                   detection_from_command_start_s=round(instant-wall,3),stop_from_command_start_s=elapsed,partial_bytes=int(obs[1]),partial_entries=int(obs[2]),writer_status=made.returncode,exit=73,restart="ready, clean")
    # Test no-follow policy on a separate bounded directory with a single link.
    cmd="import pathlib,tempfile,runpy,os; m=runpy.run_path('/opt/bsr/hosted/watch-scratch.py'); t=tempfile.TemporaryDirectory(); d=pathlib.Path(t.name); (d/'link').symlink_to('/usr'); fd=os.open(d,m['DIRECTORY']); assert m['measure'](fd)[1]==2"
    one("python3","-Ic",cmd)
    record("scratch-symlink",outside_traversal=False)

def gateway():
    with instance():
        run("docker","cp",name+":/usr/local/bin/caddy",scratch/"caddy")
    case=run("python3",dep/"validation/gateway-canary.py","--caddy",scratch/"caddy",timeout=90)
    lines=[l for l in case.stdout.decode().splitlines() if l.startswith("CASE ")]
    assert len(lines)==22 and all(l.split()[-1]=="0" for l in lines)
    record("gateway-cases",count=22,all_upstream_body_bytes_zero=True)

if __name__=="__main__":
    task=sys.argv[1]
    try:
        globals()[task]()
        record(task,status="PASS")
    except Exception as e:
        trace=[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(e.__traceback__) if Path(f.filename).parent==tests]
        record(task,status="FAIL",exception=type(e).__name__,trace=trace)
        sys.exit(1)
