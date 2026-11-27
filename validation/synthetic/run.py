"""Orchestrate the two synthetic admissions, timed browser workflows and scientific replays."""
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile
import time

here = Path(__file__).resolve().parent
sys.path.insert(0,str(here.parent))
from kernel_limits import cgroup_rows, check_v2
image = sys.argv[1]
limits = ["--cpus=2","--memory=4000000000","--memory-swap=4000000000"]
root = Path(tempfile.mkdtemp(prefix="bsr-synth-"))
# All result files are disposable runner scratch. Only aggregate values are printed.
root.chmod(0o755)
active = []
def run(args, **kwargs):
    return sp.run(args,check=True,timeout=900,**kwargs)
def capture(args):
    return run(args,stdout=sp.PIPE,text=True).stdout.strip()
def mount(src,dst,writable=False):
    spec = f"type=bind,src={src},dst={dst}"
    return ["--mount",spec if writable else spec+",readonly"]
def cleanup(name):
    sp.run(["docker","rm","-f",name],stdout=sp.DEVNULL,stderr=sp.DEVNULL,timeout=20)
def measure(**fields):
    print("MEASURE",json.dumps(fields,separators=(",",":")),flush=True)
def offline(command,mounts,env=(),label="offline"):
    name = "bsr-synth-"+label
    active.append(name)
    args=["docker","run","--name",name,"--rm","--pull=never","--network=none",*limits,
          "--user",f"{os.getuid()}:{os.getgid()}","--env","HOME=/tmp",*env,*mounts,image,*command]
    result = sp.run(args,capture_output=True,text=True,timeout=900)
    if result.returncode:
        # Only structural diagnostics from a synthetic run, never table bodies.
        errs=[r for r in (result.stderr+"\n"+result.stdout).splitlines() if r.startswith(("Error","Execution halted"))]
        raise RuntimeError(label+" failed: "+" ".join(errs[-3:])[:450])
    return result.stdout
def fixtures():
    (root/"fixtures").mkdir()
    (root/"exports").mkdir()
    offline(["Rscript","--vanilla","/generator.R"],
        mount(here/"fixtures.R","/generator.R")+mount(root,"/work",True),
        ["-e","BSR_WORK=/work","-e","BSR_OUT=/work"],"fixtures")
    with (here/"fixtures.tsv").open() as f:
        rows=list(csv.DictReader(f,delimiter="\t"))
    assert len(rows)==6
    for r in rows:
        p=root/"fixtures"/r["fixture"]/(r["input"]+".txt")
        actual=hashlib.sha256(p.read_bytes()).hexdigest()
        if p.stat().st_size!=int(r["bytes"]) or actual!=r["sha256"]:
            raise RuntimeError("Canonical fixture mismatch "+r["fixture"]+"/"+r["input"]+" SHA="+actual)
        measure(fixture=r["fixture"],input=r["input"],bytes=p.stat().st_size,sha256=actual)
def wrapper(mode,regime,mib):
    mounts=[]
    prefix=""
    if mib==10:
        prefix+="options(shiny.maxRequestSize = 10 * 1024^2)\n"
    if mode=="scientific":
        directory=root/("trace-"+regime)
        directory.mkdir(mode=0o777)
        directory.chmod(0o777)
        mounts+=mount(directory,"/measure",True)+mount(here/"trace.R","/bench/trace.R")
        prefix+=f'options(bsr.bench.regime = "{regime}")\nsource("/bench/trace.R")\n'
    if prefix:
        f=root/(f"wrapper-{mode}-{regime}-{mib}.R")
        f.write_text(prefix+(here.parents[1]/"app.R").read_text())
        mounts+=mount(f,"/srv/breastsubtyper/app.R")
    return mounts
def option(mib,mounts):
    script='invisible(source("/srv/breastsubtyper/app.R"));cat(getOption("shiny.maxRequestSize",5*1024^2))'
    observed=float(offline(["Rscript","--vanilla","-e",script],mounts,label=f"option-{mib}").strip())
    assert observed==mib*1024**2
    measure(installed_wrapper_option_bytes=int(observed),mib=mib)
def session(mode,regime,mib):
    name=f"bsr-synth-{mode}-{regime}-{mib}"
    active.append(name)
    mounts=wrapper(mode,regime,mib)
    if mode=="boundary":option(mib,mounts)
    args=["docker","run","-d","--name",name,"--pull=never",*limits,"-p","127.0.0.1:3838:3838",
          *mounts,image]
    cid=capture(args)
    sampler=None
    stop=root/(name+".stop")
    samples=root/(name+".jsonl")
    try:
        pid=json.loads(capture(["docker","inspect",name]))[0]["State"]["Pid"]
        hierarchy=cgroup_rows(pid)
        gate=check_v2(hierarchy,sorted(os.sched_getaffinity(pid)),cid)
        h=next(h for h in hierarchy if h["version"]=="cgroup2" and cid in h["membership"])
        assert gate["status"]=="PASS" and h["mount_root"]=="/" and cid not in Path("/proc/self/cgroup").read_text()
        readbacks=[dict(path=Path(l["path"]).name,cpu=l["controls"].get("cpu.max"),
             memory=l["controls"].get("memory.max"),swap=l["controls"].get("memory.swap.max"))
             for l in h["levels"]]
        measure(session=name,gate=gate["status"],levels=readbacks)
        with samples.open("w") as out:
            sampler=sp.Popen(["sudo","-n",sys.executable,str(here/"observe.py"),h["levels"][0]["path"],
                              f"/proc/{pid}/root/tmp",str(stop)],stdout=out)
        until=time.monotonic()+120
        while True:
            probe=sp.run(["curl","-fsS","--max-time","12","http://127.0.0.1:3838/"],capture_output=True)
            if not probe.returncode and b"iBreastSubtypeR" in probe.stdout: break
            if time.monotonic()>=until:raise TimeoutError("No application HTML")
            time.sleep(.5)
        cmd=["node",str(here/"browser.cjs"),mode,regime,str(mib*1024**2),str(root)]
        env=dict(os.environ,BSR_CHROMIUM=shutil.which("google-chrome") or shutil.which("chromium") or "")
        result=sp.run(cmd,env=env,timeout=900,stdout=sp.PIPE,text=True)
        records=[]
        for line in result.stdout.splitlines():
            if line.startswith("MEASURE "):
                records.append(json.loads(line[8:]))
                print(line,flush=True)
        if result.returncode:
            probe=root/("trace-"+regime)/"trace.tsv"
            if mode=="scientific" and probe.exists():
                measure(session=name,partial_trace=probe.read_text().splitlines())
            raise RuntimeError("Browser failed in "+name)
        cmd="find /var/log/shiny-server -name '*.log' -type f -exec grep -hE 'Mapping\\(\\) -> RawCounts = (TRUE|FALSE)$' {} +"
        flags=capture(["docker","exec",name,"sh","-c",cmd+"; true"]).splitlines()
        want=[] if mode in ("boundary","admission") else ["Mapping() -> RawCounts = "+str(regime=="raw").upper()]
        assert flags==want,("unexpected Mapping records",flags,want)
        measure(session=name,mapping_flags=flags)
        if mode=="scientific":
            trace=(root/("trace-"+regime)/"trace.tsv").read_text().splitlines()
            stats={}
            classifiers=[]
            for line in trace:
                key,value=line.strip().split("\t")
                if key=="mapping_args":measure(session=name,actual_mapping=value)
                elif key=="classifier_args":classifiers.append(value)
                elif key=="upload_option":assert int(value)==mib*1024**2
                else:stats.setdefault(key,[]).append(float(value))
            assert classifiers==["BS_parker","BS_sspbc","BS_Multi"]
            assert len(stats[".read_shiny_metadata"])==2 and len(stats[".read_shiny_expression"])==1
            measure(session=name,scientific_seconds=stats,verified_classifier_args=classifiers)
    finally:
        stop.touch()
        try:
            if sampler:
                if sampler.wait(timeout=12):raise RuntimeError("Resource observer failed")
                data=[json.loads(l) for l in samples.read_text().splitlines()]
                assert data
                final=data[-1]
                measure(session=name,peak=final["peak"],cpu_us=final["cpu"]-data[0]["cpu"],
                    temp_start=data[0]["temp"],temp_max=max(r["temp"] for r in data),
                    temp_end=final["temp"],max_files=max(r["files"] for r in data),samples=len(data),
                    events=final["events"],max_swap=max(r["swap"] for r in data))
                assert not any(final["events"][k] for k in ("oom","oom_kill","oom_group_kill"))
                for r in locals().get("records",[]):
                    if mode!="timing" or "start_ms" not in r:continue
                    start=r["start_ms"];end=start+r["ms"]
                    a=min(data,key=lambda d:abs(d["ms"]-start))
                    b=min(data,key=lambda d:abs(d["ms"]-end))
                    window=[d for d in data if start<=d["ms"]<=end]
                    measure(session=name,stage_resources=r["stage"],cpu_us=b["cpu"]-a["cpu"],
                        cumulative_peak_at_sample=b["peak"],
                        sampled_temp=max([a["temp"],b["temp"]]+[d["temp"] for d in window]),
                        sampled_ram=max([a["ram"],b["ram"]]+[d["ram"] for d in window]))
        finally:
            cleanup(name)
def main():
    measure(local_image=capture(["docker","image","inspect","-f","{{.Id}} {{.Size}}",image]))
    fixtures()
    if os.environ.get("BENCH_PHASE","full")=="full":
        session("admission","norm",5)
        session("boundary","norm",5)
        session("boundary","norm",10)
    for regime,mib in [("raw",5),("norm",10)]:
        session("timing",regime,mib)
        session("scientific",regime,mib)
        out=offline(["Rscript","--vanilla","/compare.R",regime],
            mount(root,"/work")+mount(here/"compare.R","/compare.R")+
            mount(here.parent/"integrated"/"synthetic-ror.R","/candidate-ror.R"),label="parity-"+regime)
        for line in out.splitlines():
            if line.startswith("COMPARE "):print(line,flush=True)
if __name__=="__main__":
    try:main()
    finally:
        for name in active:cleanup(name)
        shutil.rmtree(root)
