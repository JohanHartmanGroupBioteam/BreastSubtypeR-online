"""Read image metadata and verify protected runtime assets. No application data."""
import hashlib
import json
import os
import re
import subprocess as sp
from pathlib import Path
from contract import base,image,dep,scratch,run,text,one,record,label

run("docker","pull","--platform","linux/amd64",base,timeout=300)
for tag, fname in ((base,"base"),(image,"image")):
    data=run("docker","image","inspect",tag).stdout
    (scratch/(fname+".json")).write_bytes(data)
    cfg=json.loads(data)[0]
    # Read system metadata as a disposable inventory operation; the app test uses the exact chart identity.
    script="""find / -xdev -type f -perm /6000 -printf '%p\\n' 2>/dev/null | sort > /tmp/.setid04
find / -xdev ! -type l -perm -g+w -printf '%G\\n' 2>/dev/null | sort | uniq -c
echo SPECIAL
cat /tmp/.setid04
echo ACCOUNTS
getent passwd 1000 || :
getent group 1000 || :
echo OWN
find / -xdev ! -type l \\( -uid 1000 -o \\( -gid 1000 -perm -g+w \\) \\) -print 2>/dev/null; true"""
    data=text("docker","run","--rm","--label",label,"--network","none","--user","0:0","--entrypoint","/bin/sh",tag,"-c",script)
    gr,rest=data.split("SPECIAL\n");special,rest=rest.split("ACCOUNTS\n");acct,owned=rest.split("OWN",1)
    owned=owned.strip().splitlines()
    record("user-and-system-bits-"+fname,acct=acct.strip().splitlines(),group_writables={i.split()[1]:int(i.split()[0]) for i in gr.splitlines() if i.strip()},
        setid=special.splitlines(),owned_or_group1000_writable=owned[:50],count=len(owned))
    assert not acct.strip() and set(owned) <= {"/tmp/bsr-hosted"}
    if fname=="image":
        assert cfg["Id"]==image and cfg["Architecture"]=="amd64" and cfg["Os"]=="linux" and cfg["Config"]["Labels"]["org.opencontainers.image.revision"]==os.environ["DEP_SHA"]
        record("image-identity",id=cfg["Id"],bytes=cfg["Size"],base=base.split("@")[1],layers=len(cfg["RootFS"]["Layers"]),deployment=os.environ["DEP_SHA"])
run("docker","save","-o",scratch/"layers.tar",image,timeout=450)
try: run("python3",dep/"validation/release-layers.py",scratch/"layers.tar",scratch/"base.json",scratch/"image.json",timeout=400)
finally: (scratch/"layers.tar").unlink(missing_ok=True)
versions=one("Rscript","--vanilla","/opt/bsr/spec/verify.R").stdout
assert b"Verified 91 locked packages on R version 4.6.2" in versions
one("Rscript", "--vanilla", "-e",
    'stopifnot(as.character(packageVersion("BreastSubtypeR")) == "1.7.1")')
one("sh","-ec",'cd /opt/bsr/library/BreastSubtypeR; sha256sum --quiet -c /opt/bsr/spec/assets.sha256; test -s DATA-PROVENANCE.md; test -s /opt/bsr/notices/NOTICE.md')
one("sh","-ec",'test "$PWD" = /srv/breastsubtyper && test "$(readlink -f /bin/sh)" = /usr/bin/bash && test -x /usr/bin/dash && test -s /opt/bsr/notices/COPYING && test -s /usr/share/doc/bsr-caddy/LICENSE')
assert one("cat","/opt/bsr/spec/package.tsv").stdout==(dep/"deps/package.tsv").read_bytes()
assert run("docker","run","--rm","--network","none","--label",label,image,check=False,timeout=15).returncode==64
history=text("docker","history","--no-trunc","--format","{{.CreatedBy}}",image)
assert not re.search(r"candidate_delta|private\.bundle|ghp_[a-zA-Z0-9]+|BEGIN .*PRIVATE KEY",history,re.I)
lock=one("cat","/opt/bsr/spec/sources.tsv").stdout
assert lock==(dep/"deps/sources.tsv").read_bytes()
for title,args in (("OS",["dpkg-query","-W","-f=${Package}\\t${Version}\\n"]),("R",["Rscript","--vanilla","-e",'x<-installed.packages();write.table(x[,c("Package","Version")],file="",sep="\\t",quote=FALSE,col.names=FALSE,row.names=FALSE)'])):
    rows=sorted(one(*args).stdout.decode().splitlines())
    record("dependency-inventory",source=title,count=len(rows),sha256=hashlib.sha256(("\n".join(rows)+"\n").encode()).hexdigest())
record("layers-runtime-assets-lock",status="PASS",lock_sha256=hashlib.sha256(lock).hexdigest(),locked=len(lock.splitlines()))
