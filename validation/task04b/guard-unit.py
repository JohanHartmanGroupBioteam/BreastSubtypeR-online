import os
import runpy
import tempfile
from pathlib import Path
m=runpy.run_path(str(Path(os.environ["GITHUB_WORKSPACE"])/"hosted/watch-scratch.py"))
with tempfile.TemporaryDirectory() as td:
    p=Path(td)
    fd=os.open(p,m["DIRECTORY"])
    try:
        (p/"link").symlink_to("/usr")
        assert m["measure"](fd)[1]==2
        f=p/"large"
        with f.open("wb") as stream:stream.truncate(65*1024**2)
        try: m["measure"](fd)
        except m["BudgetExceeded"] as e:assert e.args[0]=="bytes"
        else:raise AssertionError("byte budget")
        f.unlink()
        for n in range(4100):(p/str(n)).touch()
        try: m["measure"](fd)
        except m["BudgetExceeded"] as e:assert e.args[0]=="entries"
        else:raise AssertionError("entry budget")
    finally:os.close(fd)
print("PASS synthetic no-follow and bounded resource pressure checks")
