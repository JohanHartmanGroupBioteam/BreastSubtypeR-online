"""Read three checksummed private shell fixtures. Emit only allowlisted diagnostic categories."""
import os,sys,base64,hashlib,json,re,subprocess as sp
from pathlib import Path
root=Path(os.environ["PRIVATE"])
digests={'start': '2b619ee450fbdf24124d30f713efb85c3f24df3ce8bd73eeebc74c5ef61e30f2', 'suite': '0cb947b414b07ef9d5c61680cc746df770f1e416bd682093b5df8d7f24fbabf2', 'observer': '11d962db9c151463df1afd61a2a87b7cb8fde59418bd4fba21ef0ef54b816451', 'traced': 'f1058f02d21aed0818d28a1139cbc8c28b790b2ba923b09ed6def7ba64beb95a'}
if sys.argv[1]=="stage":
    p=json.loads(base64.b64decode(os.environ.pop("STUB_INPUT"),validate=True))
    assert set(p)==set(digests)
    for k,val in p.items():
        b=base64.b64decode(val,validate=True)
        assert hashlib.sha256(b).hexdigest()==digests[k]
        (root/k).write_bytes(b);(root/k).chmod(0o444)
    print("PASS verified minimal private shell fixture digests")
else:
    image="rocker/shiny@sha256:e1d27def9a616b1af71997f9e7fde05591328042ad10eebf118b460ffafe9a5b"
    sp.run(["docker","pull","--platform","linux/amd64",image],capture_output=True,check=True,timeout=150)
    for sup,suite in [("start","observer"),("traced","observer")]:
        cmd=["docker","run","--rm","--label","bsr03.job="+os.environ["GITHUB_RUN_ID"],"--user","999","--network","none","--cpus=2","--memory=4000000000","--memory-swap=4000000000","--read-only","--tmpfs","/tmp:rw,nosuid,nodev,size=128m,nr_inodes=8192,mode=1777","-v",str(root/sup)+":/opt/bsr/hosted/start.sh:ro","-v",str(root/suite)+":/check:ro","--entrypoint","bash",image,"/check"]
        result=sp.run(cmd,capture_output=True,timeout=40)
        print("RESULT "+json.dumps({"check":"shell_control","fixture":sup+"_"+suite,"exit":result.returncode}))
        for line in result.stdout.decode(errors="replace").splitlines():
            if re.fullmatch(r"CHECK (Rscript|caddy) [0-9]+ [0-9]+ [a-z]+|CHECK_LINE [0-9]+|CHECK_ROLE (Rscript|caddy) [0-9]+|STUB_OBSERVATION [a-z_]+ [0-9]+|Hosted (R worker|gateway|supervisor) (startup|runtime) failure \(status [0-9]+\)\.",line):
                print("RESULT "+json.dumps({"check":"stub_observation","event":line}))
