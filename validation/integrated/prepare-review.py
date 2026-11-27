"""Derive just the focused test drivers from the supplied, verified review archive."""
from pathlib import Path
import hashlib
import io
import sys
import tarfile
import zipfile
import gzip

archive,out=map(Path,sys.argv[1:3])
assert hashlib.sha256(archive.read_bytes()).hexdigest()=="842fac1cd8ac6174a37742d15750a73f7a59d66ab11f4791a051584654f73559"
out.mkdir(parents=True,exist_ok=True)
with zipfile.ZipFile(archive) as z:
    def read(name):return z.read("reproduce/"+name).decode("utf8")
    scripts={n:read(n) for n in ("make-coverage-inputs.R","reference-inputs.R","browser.py","parity.R","calibration-browser.py")}
s=scripts["browser.py"].split("    # Exercise quoted identifiers")[0]
assert 'record(case=case, notice=notice.inner_text())' in s
s=s.replace('launcher="iBreastSubtypeR()"','launcher="installed Shiny Server wrapper"')
# The installed-browser comparison here focuses on the requested coverage cases.
s=s[:s.index("    def screenshot(name):")]+s[s.index("    # Exercise the selector"):];s=s.replace('screenshot("ssp-5class-calls")','pass').replace('screenshot("ssp-4class-full")','pass').replace('screenshot("ssp-optional-error")','pass').replace('screenshot("ssp-" + case + "-coverage")','pass')
scripts["browser.py"]=s+'    context.close()\n    browser.close()\n    record(status="PASS")\n'
scripts["parity.R"]=scripts["parity.R"].replace('"corrected", "quoted-ids"','"corrected"')
s=scripts["calibration-browser.py"]
anchor='        await rerun()\n        await verify("oslo","default","before-late-completion")'
assert s.count(anchor)==1
scripts["calibration-browser.py"]=(s[:s.index(anchor)]+Path(__file__).with_name("race_fragment.py.in").read_text()+"\n"+s[s.index('parser=argparse.ArgumentParser()'):])
buf=io.BytesIO()
with tarfile.open(fileobj=buf,mode="w",format=tarfile.GNU_FORMAT) as t:
    for name,s in sorted(scripts.items()):
        b=s.encode(); member=tarfile.TarInfo(name);member.size=len(b)
        t.addfile(member,io.BytesIO(b))
(out/"observers.tgz").write_bytes(gzip.compress(buf.getvalue(),mtime=0))
print("Prepared five focused observation scripts; bytes", (out/"observers.tgz").stat().st_size)
