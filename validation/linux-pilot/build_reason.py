import re,sys
from pathlib import Path
s=Path(sys.argv[1]).read_text(errors="replace")
for key in ("No space left","out of memory","not found","checksum","failed to fetch","403 Forbidden","404 Not Found","429 Too Many","certificate","timeout","failed to calculate","ERROR: dependency","failed to solve","R CMD INSTALL"):
    if key.lower() in s.lower():print("DIAGNOSTIC",key)
for pattern in (r"exit code: (\d+)",r"ERROR: failed to (?:solve|build)",r"(?m)^#\d+ \[stage-\d+ (\d+/\d+)\]"):
    found=re.findall(pattern,s)
    if found:print("BUILD_STAGE",found[-1])
