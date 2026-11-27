"""Make a byte-reproducible build input from the verified, privately supplied candidate bundle."""
import argparse
import hashlib
import io
from pathlib import Path
import subprocess
import tarfile
import tempfile

COMMIT = "ba1e04e9381c62e7b1b6c9f76c132f6f7288647b"
TREE = "c6a1f4102a5719d7901cf078a88b2b6fbc564582"
BRANCH = "refs/heads/integration/shiny-selector-calibration-ssp-ror"
BUNDLE = "887843a995c1b6adcb1c4e7121381621caef18ea9406942729b5282b0217a4c3"
UPSTREAM = "https://github.com/JohanHartmanGroupBioteam/BreastSubtypeR.git"

def make(bundle, output, repo):
    if hashlib.sha256(bundle.read_bytes()).hexdigest() != BUNDLE:
        raise ValueError("Candidate bundle digest mismatch")
    def git(*args):
        return subprocess.check_output(["git", "--git-dir="+str(repo), *args])
    git("bundle","verify",str(bundle.resolve()))
    git("fetch","--quiet",str(bundle.resolve()),BRANCH)
    assert git("rev-parse","FETCH_HEAD","FETCH_HEAD^{tree}").decode().splitlines()==[COMMIT,TREE]
    output.mkdir(parents=True,exist_ok=True)
    target=output/"package.tar"
    items=git("ls-tree","-rz",COMMIT).split(b"\0")
    count=0
    base="a7714c817485edf72cb2ff61879f257dfcdffd67"
    previous={line.split(b"\t",1)[1]:line.split(b"\t")[0] for line in git("ls-tree","-rz",base).split(b"\0") if line}
    changed=[]
    manifest=[]
    executable=[]
    with tarfile.open(target,"w",format=tarfile.GNU_FORMAT) as tar:
        for record in filter(None,items):
            meta,path=record.split(b"\t",1)
            mode,kind,oid=meta.split()
            assert mode in (b"100644",b"100755") and kind==b"blob"
            content=git("cat-file","blob",oid.decode())
            assert hashlib.sha1(b"blob "+str(len(content)).encode()+b"\0"+content).hexdigest()==oid.decode()
            item=tarfile.TarInfo("source/"+path.decode())
            item.mode=int(mode[-3:],8)
            item.size=len(content)
            tar.addfile(item,io.BytesIO(content))
            filename=path.decode()
            if previous.pop(path,None)!=meta:changed.append((filename,content,item.mode))
            manifest.append(hashlib.sha256(content).hexdigest()+"  ./"+filename)
            if item.mode==0o755:executable.append("./"+filename)
            count+=1
    assert not previous, "Unexpected deletions in frozen candidate"
    print("Verified candidate",COMMIT,TREE,count,"blobs")
    digest=hashlib.sha256(target.read_bytes()).hexdigest()
    assert digest=="dd7a96d90c006e261ee8ccdc4f5074d060e56ab82546dc21c4a884cbb57f65f7"
    additions=[("files/"+n,c,m) for n,c,m in changed]
    additions.extend([("hashes",("\n".join(manifest)+"\n").encode(),0o644),
                      ("executables",("\n".join(sorted(executable))+"\n").encode(),0o644)])
    # Uncompressed tar secret avoids compressor-version differences.
    with tarfile.open(output/"overlay.tar","w",format=tarfile.GNU_FORMAT) as tar:
        for filename,content,mode in additions:
            item=tarfile.TarInfo(filename);item.mode=mode;item.size=len(content)
            tar.addfile(item,io.BytesIO(content))
    target.unlink()
    print("Verified canonical source archive",digest)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("bundle",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--bare-repo",type=Path,help="Dedicated scratch clone with the public prerequisite")
    a=p.parse_args()
    with tempfile.TemporaryDirectory() as scratch:
        repo=a.bare_repo or Path(scratch)/"source.git"
        if not a.bare_repo:
            subprocess.run(["git","clone","--bare","--quiet",UPSTREAM,str(repo)],check=True)
        make(a.bundle,a.output,repo)
