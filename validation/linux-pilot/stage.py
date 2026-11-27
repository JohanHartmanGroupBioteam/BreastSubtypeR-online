"""Recover two immutable increments. Subprocess streams stay private."""
import base64
import hashlib
import os
from pathlib import Path
import subprocess as sp

root = Path(os.environ["PRIVATE"])
package = "b8a449c77100af9253da13927555454378832f32"
deployment = "c3e081c92159286cfbf9437e472799a183256bc2"
corrected = "4a441da0e31ede14472caec602e41f729e8803b1"
payloads = [os.environ.pop("PKG_A") + os.environ.pop("PKG_B"), os.environ.pop("DEP")]
env = {k: os.environ[k] for k in ("HOME","PATH","LANG") if k in os.environ}
env.update(GIT_TERMINAL_PROMPT="0", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
def command(*args):
    p = sp.run(args, env=env, capture_output=True)
    if p.returncode:
        raise RuntimeError("Private source verification command failed")
    return p.stdout.decode().strip()
for name, remote, base, sha, tree, encoded in zip(
    ("package","deployment"),("BreastSubtypeR","BreastSubtypeR-online"),
    ("a7714c817485edf72cb2ff61879f257dfcdffd67","2ba8006b61a667aa0adfac5d3c3cf10bc7b07399"),
    (package,corrected),("084e3d65aea6a732a052ffaa9a06bc27ae610e3e","626f2fdde9e5e2f4b072a2276497193695cbb7f1"),payloads):
    repo = root / name
    command("git","init","-q",repo)
    def git(*args): return command("git","-C",repo,*args)
    git("fetch","--quiet","--no-tags","https://github.com/JohanHartmanGroupBioteam/"+remote+".git",base)
    git("update-ref","refs/heads/prerequisite",base)
    transfer = root / "transfer"
    transfer.write_bytes(base64.b64decode(encoded, validate=True))
    try:
        git("bundle","verify",str(transfer))
        refs = git("bundle","list-heads",str(transfer)).splitlines()
        assert len(refs)==1 and refs[0].split()[0]==sha
        git("fetch","--quiet",str(transfer),refs[0].split()[1])
        assert git("rev-parse","FETCH_HEAD","FETCH_HEAD^{tree}").splitlines()==[sha,tree]
        git("checkout","--quiet","--detach",sha)
    finally:
        transfer.unlink()
    if name=="deployment":
        assert git("rev-parse","HEAD^","HEAD~2","HEAD~3","HEAD~3^{tree}").splitlines()==["b3bf648f375cdd2f378b443620c12044d3abbe7e","d30fd931c5d41b12261e1eba8ba02cdae31bc9f7",deployment,"12c2884beab7125f3696cc7133b4b870a28e0104"]
        archive=root/"deployment.tar"
        git("-c","core.autocrlf=false","-c","tar.umask=0022","archive","--format=tar","--prefix=deployment/","--output",str(archive),sha)
        try:
            with archive.open("rb") as f:assert hashlib.file_digest(f,"sha256").hexdigest()=="e75609e45729a002239399816146bf79be45c7cbf8a6dd7904a710ff02301aaa"
        finally:archive.unlink()
    else:
        assert git("rev-parse","HEAD^","HEAD^^{tree}").splitlines()==["797dc766b766f50b78ac6d229303bcaf193998f0","9f7be5ea7a0b95099b1782d5ef8607ace98e7f55"]
command("python3",root/"deployment/hosted/package-context.py",root/"input","--checkout",root/"package")
assert hashlib.file_digest((root/"input/package.tar").open("rb"),"sha256").hexdigest()=="4bf3e3797eb1773d07e87bad0b9a6810b5b866af7e78cfcbf796eb59dc8abb48"
print("PASS verified both frozen identities, correction parent, package archive and private transfer retirement")
