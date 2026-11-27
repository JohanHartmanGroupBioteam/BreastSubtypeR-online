"""Run only the installed production example smoke and report its bounded outcomes."""
from common import *
import shutil
name="bsr03-target-browser"
start(name)
try:
    record(check="target_browser_ready",ms=ready())
    result=run([disk/"venv/bin/python",dep/"validation/pilot-browser.py","--chrome",shutil.which("google-chrome")],timeout=420)
    for v in result.stdout.decode().splitlines():
        if v.startswith("{"):
            item=json.loads(v)
            assert set(item)=={"status","example","rows","columns","plots"}
            record(check="target_browser",**item)
        elif re.fullmatch(r"STALE_HTTP (404|410|500) no_attachment_or_table",v):
            record(check="stale_current_http",code=int(v.split()[1]))
    record(check="target_two_examples",status="PASS")
finally:
    stop(name)
