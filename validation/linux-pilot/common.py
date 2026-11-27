"""Bounded local Docker observations; callers publish only explicit aggregate fields."""
import os, json, re, subprocess as sp, time
from pathlib import Path
from urllib.request import urlopen
private=Path(os.environ["PRIVATE"])
disk=Path(os.environ["DISK"])
dep=private/"deployment"
harness=Path(__file__).resolve().parent
label="bsr03.job="+os.environ["GITHUB_RUN_ID"]
limits=["--cpus=2","--memory=4000000000","--memory-swap=4000000000"]
url="http://127.0.0.1:3838"
scratch=["--tmpfs","/tmp:rw,nosuid,nodev,size=128m,nr_inodes=8192,mode=1777"]
def run(args,timeout=360,ok=True):
    result=sp.run([str(a) for a in args],capture_output=True,timeout=timeout)
    if ok and result.returncode:
        raise RuntimeError("subprocess status "+str(result.returncode))
    return result
def docker(*args,**kw):
    # Diagnostic commands in this harness explicitly select their executable.
    # App starts without a command always exercise the release entry point.
    args=list(args)
    if args and args[0]=="run" and "--entrypoint" not in args:
        i=next((i for i,a in enumerate(args) if a in ("bsr03:deployment","bsr03:frozen")),None)
        if i is not None and i+1<len(args):
            exe=args.pop(i+1)
            assert exe in ("sh","bash","Rscript","cat","stat")
            args[i:i]=["--entrypoint",exe]
    return run(["docker",*args],**kw)
def out(*args):return docker(*args).stdout.decode().strip()
def record(**data):print("RESULT "+json.dumps(data,separators=(",",":")),flush=True)
def mount(p,q,w=False):return ["--mount",f"type=bind,src={Path(p).resolve()},dst={q}"+("" if w else ",readonly")]
def start(name,variant="deployment",extra=(),cmd=()):
    docker("run","--pull=never","-d","--name",name,"--label",label,*limits,"--read-only",*scratch,
           "-e","BSR_HOSTED_PROFILE=example-only","-p","127.0.0.1:3838:3838",*extra,"bsr03:"+variant,*cmd)
def ready():
    now=time.monotonic()
    while time.monotonic()-now<85:
        try:
            with urlopen(url,timeout=3) as res:
                if res.status==200 and b"iBreastSubtypeR" in res.read():return round(1000*(time.monotonic()-now))
        except OSError:pass
        time.sleep(.25)
    raise TimeoutError("readiness")
def stop(name):docker("rm","-fv",name,ok=False)
def resources(name):
    dest=disk/(name+".json")
    run(["python3",dep/"validation/cgroups.py",name,dest])
    data=json.loads(dest.read_text())
    levels=next(x["levels"] for x in data["hierarchy"] if x["version"]=="cgroup2")
    record(check="cgroups",name=name,affinity=len(data["gate"]["permitted_cpus"]),limits=[{k:v for k,v in level["controls"].items() if k in ("cpu.max","memory.max","memory.swap.max")} for level in levels])
    return Path(levels[0]["path"])
