from common import *
from urllib.request import Request,urlopen
from urllib.error import HTTPError
import shutil
failures=[]
def test(key,fn):
    try:
        fn();record(check=key,status="PASS")
    except Exception as e:
        failures.append(key);record(check=key,status="FAIL",reason=type(e).__name__,lines=[t.lineno for t in __import__("traceback").extract_tb(e.__traceback__) if Path(t.filename)==Path(__file__)])
    finally:
        stop("bsr03-life")
name="bsr03-life"
def profile(value):
    args=[] if value is None else ["-e","BSR_HOSTED_PROFILE="+value]
    r=docker("run","--rm","--label",label,"--network=none",*limits,*args,"bsr03:deployment",ok=False)
    assert r.returncode==64 and b"Invalid hosted configuration." in r.stderr
for value in (None,"research-uploads"):test("refused_profile_"+str(value),lambda v=value:profile(v))
def inject(variant,kind):
    start(name,variant);t=ready()
    for _ in range(200):
        logs=docker("logs",name)
        if b"Hosted gateway ready." in logs.stdout+logs.stderr:break
        time.sleep(.1)
    else:raise TimeoutError("Supervisor readiness announcement")
    group=resources(name);before=(group/"memory.events").read_text()
    pid=out("exec",name,"sh","-ec",('pgrep -P 1 -x R' if kind=="worker" else 'pgrep -P 1 -x caddy'))
    assert pid.isdigit()
    docker("exec",name,"kill","-KILL",pid)
    rc=int(docker("wait",name,timeout=15).stdout)
    logs=docker("logs",name)
    message=logs.stdout+logs.stderr
    label_text=b"R worker" if kind=="worker" else b"gateway"
    if variant=="frozen":
        assert rc==1 and b"Hosted process ended." in message
    else:
        assert rc==137 and b"Hosted "+label_text+b" runtime failure (status 137)." in message
    assert not json.loads(out("inspect",name))[0]["State"]["Running"]
    record(check="child_exit",revision=variant,child=kind,exit=rc,ready_ms=t,oom_killed=json.loads(out("inspect",name))[0]["State"]["OOMKilled"],prekill_oom_counters=dict(line.split() for line in before.splitlines()))
for variant in ("deployment",):
    for kind in ("worker","gateway"):test(variant+"_"+kind,lambda v=variant,k=kind:inject(v,k))
def storage():
    cmd=["bash","-ec",'mkdir -m 700 /tmp/bsr-hosted /tmp/bsr-hosted/worker; touch /tmp/bsr-hosted/worker/obsolete /tmp/unrelated-test-sentinel; exec bash /opt/bsr/hosted/start.sh']
    start(name,cmd=cmd);t=ready()
    docker("exec",name,"sh","-ec",'test -e /tmp/unrelated-test-sentinel && test ! -e /tmp/bsr-hosted/worker/obsolete && test "$(stat -c %a /tmp/bsr-hosted/worker)" = 700')
    meta=json.loads(out("inspect",name))[0]
    assert meta["HostConfig"]["ReadonlyRootfs"] and not any(m["Type"]=="volume" for m in meta["Mounts"])
    listeners={}
    for proc in ("tcp","tcp6"):
        for line in out("exec",name,"cat","/proc/net/"+proc).splitlines()[1:]:
            f=line.split()
            if f[3]=="0A":
                address,port=f[1].split(":")
                listeners.setdefault(int(port,16),[]).append(address)
    record(check="listeners",gateway=listeners.get(3838,[]),worker=listeners.get(3839,[]))
    assert any(int(x,16)==0 for x in listeners[3838])
    assert listeners[3839]==["0100007F"]
    assert list(meta["HostConfig"]["PortBindings"])==["3838/tcp"]
    fs=out("exec",name,"stat","-f","-c","%S %b","/tmp").split()
    assert int(fs[0])*int(fs[1])==128*1024**2
    r=docker("exec",name,"sh","-c","dd if=/dev/zero of=/tmp/bsr-hosted/worker/fill bs=1048576 count=129",ok=False)
    assert r.returncode!=0 and b"No space left" in r.stderr
    inode_capacity=int(out("exec",name,"stat","-f","-c","%c","/tmp"));assert inode_capacity==8192
    record(check="hard_tmpfs",bytes=int(fs[0])*int(fs[1]),inode_capacity=inode_capacity,write_errno="ENOSPC")
    docker("exec",name,"rm","/tmp/bsr-hosted/worker/fill")
    assert ready()<85000
    docker("stop","-t","10",name)
    meta=json.loads(out("inspect",name))[0]
    assert meta["State"]["ExitCode"]==0 and not meta["State"]["OOMKilled"]
    docker("start",name);restart=ready()
    record(check="storage_restart",actual_bytes=int(fs[0])*int(fs[1]),enospc=True,ready_ms=t,restart_ms=restart,external=3838,loopback=3839)
test("scratch_stale_stop_restart",storage)
def mock():
    temp=disk/"canary-caddy"
    docker("create","--name",name,"--label",label,"bsr03:deployment")
    docker("cp",name+":/usr/local/bin/caddy",temp)
    report=run(["python3",dep/"validation/gateway-canary.py","--caddy",temp]).stdout.decode()
    cases=[line.split() for line in report.splitlines() if line.startswith("CASE ")]
    assert len(cases)>=18
    for _,method,route,encoding,size,status,received in cases:
        record(check="gateway_case",method=method,route=route,encoding=encoding,bytes_sent=int(size),http=int(status),received=int(received))
    temp.unlink()
test("zero_forwarded_canary_mock_upstream",mock)
def http():
    start(name);ready()
    marker=b"SYNTHETIC_TASK03_CANARY"
    for method,path in (("POST","/"),("PUT","/"),("PATCH","/"),("DELETE","/"),("POST","/session/synthetic/upload/1"),("GET","/session/synthetic/upload/1"),("HEAD","/uploadie/")):
        try:urlopen(Request(url+path,data=marker if method not in ("GET","HEAD") else None,method=method),timeout=5)
        except HTTPError as exc:assert exc.code==403 and marker not in exc.read()
        else:raise AssertionError("write route accepted")
    logs=docker("logs",name); assert marker not in logs.stdout+logs.stderr
    with urlopen(Request(url,headers={"X-Forwarded-Proto":"https","X-Forwarded-Prefix":"/pilot"})) as res:assert res.status==200
    try:
        with urlopen(url+"/pilot/") as res:code=res.status
    except HTTPError as exc:code=exc.code
    record(check="unstripped_path",http=code)
test("ordinary_http_policy",http)
def cleanup_in_place():
    # A test-only parent inspects the same tmpfs after the real supervisor exits.
    wrapper='bash /opt/bsr/hosted/start.sh & p=$!; trap "kill -TERM $p" USR1; while kill -0 "$p" 2>/dev/null; do wait "$p" || true; done; test -e /tmp/peer-owned && test ! -e /tmp/bsr-hosted/worker'
    start(name,cmd=["bash","-c",wrapper]);ready()
    docker("exec",name,"sh","-ec","touch /tmp/peer-owned /tmp/bsr-hosted/worker/owned")
    docker("kill","--signal=USR1",name)
    assert int(docker("wait",name,timeout=20).stdout)==0
test("cleanup_on_same_scratch",cleanup_in_place)
def full_start():
    cmd=["bash","-c","dd if=/dev/zero of=/tmp/fill bs=1M count=129 2>/dev/null || true; exec bash /opt/bsr/hosted/start.sh"]
    start(name,cmd=cmd)
    rc=int(docker("wait",name,timeout=25).stdout)
    logs=docker("logs",name)
    data=logs.stdout+logs.stderr
    record(check="startup_at_scratch_limit",exit=rc,diagnoses_storage=(b"scratch allocation exhausted" in data))
    assert rc==73 and b"scratch allocation exhausted" in data and b"SYNTHETIC_TASK03_CANARY" not in data
test("scratch_exhausted_start",full_start)
def entrypoints():
    tag="bsr03:deployment"
    # Ordinary command arguments are rejected by the image itself.
    a=run(["docker","run","--rm","--label",label,"--network=none","-e","BSR_HOSTED_PROFILE=example-only",tag,"Rscript","--version"],ok=False)
    assert a.returncode==64
    a=run(["docker","run","--rm","--label",label,"--network=none","--user","1000","-e","BSR_HOSTED_PROFILE=example-only",tag],ok=False)
    assert a.returncode==64 and b"runtime UID" in a.stderr
    docker("run","--rm","--label",label,"--network=none",tag,"sh","-ec","test -z \"$(ls -A /srv/shiny-server)\" && test ! -e /opt/shiny-server/samples && ! grep -Eq '^[[:space:]]*(listen|site_dir|app_dir)' /etc/shiny-server/shiny-server.conf")
    src='p<-find.package("BreastSubtypeR");stopifnot(file.exists(file.path(p,"HOSTED-ONLY"))); f<-function(e) inherits(try(force(e),silent=TRUE),"try-error");stopifnot(f(BreastSubtypeR::iBreastSubtypeR()),f(sys.source(file.path(p,"ShinyBreastSubtypeR","ui.R"),new.env())),f(sys.source("/srv/breastsubtyper/app.R",new.env())),f(BreastSubtypeR:::.shiny_hosted_profile("local")))'
    docker("run","--rm","--label",label,"--network=none",*limits,tag,"Rscript","--vanilla","-e",src)
    conf=docker("run","--rm","--label",label,"--network=none","-e","BSR_HOSTED_PROFILE=example-only","-e","BSR_MAX_ITERATIONS=50",tag,ok=False)
    assert conf.returncode==64
    record(check="entrypoint_guards",vanilla=True,site_empty=True,invalid_uid=64,lower_ceiling=64)
test("guarded_image",entrypoints)
def fixture(path):
    a=docker("run","--rm","--label",label,"--network=none",*limits,*scratch,"--read-only",*mount(path,"/check"),"bsr03:deployment","bash","/check",ok=False)
    lines=a.stdout.decode(errors="replace").splitlines()
    for x in lines:
        if re.fullmatch(r"PASS (worker|gateway) startup [0-9]+|PASS application-object refusal HTTP 500|PASS timely application-object refusal|FAIL intended stub was not invoked|FAIL (worker|gateway) stub expected [0-9]+ observed [0-9]+",x):
            record(check="fixture_observation",result=x)
    assert a.returncode==0
test("pinned_shell_stubs",lambda:fixture(dep/"validation/supervisor-stubs.sh"))
test("native_app_object_refusal",lambda:fixture(harness/"native-route.sh"))
def startup_health():
    start(name)
    until=time.monotonic()+45;early=set()
    while time.monotonic()<until:
        try:
            with urlopen(url,timeout=1) as reply:
                if reply.status==200 and b"iBreastSubtypeR" in reply.read():break
        except HTTPError as exc:early.add(exc.code)
        except OSError:early.add(0)
        time.sleep(.05)
    else:raise TimeoutError("startup")
    for _ in range(90):
        state=json.loads(out("inspect",name))[0]["State"]["Health"]["Status"]
        if state=="healthy":break
        time.sleep(.5)
    assert state=="healthy" and 502 not in early
    record(check="health",before_ready=sorted(early),final=state)
test("start_order_and_health",startup_health)
if failures:raise SystemExit(1)
