"""Sample a server cgroup and its private /tmp from the runner, outside the container."""
import json
import os
import sys
import time
from pathlib import Path

group, scratch, stop = map(Path, sys.argv[1:])
if not group.is_dir() or not scratch.is_dir():
    raise RuntimeError("Server cgroup or temp directory is inaccessible")
def count(file):
    return dict((k,int(v)) for k,v in (r.split() for r in (group/file).read_text().splitlines()))
def usage():
    files = size = 0
    def fail(error):
        if not isinstance(error,FileNotFoundError):
            raise error
    for parent, _, names in os.walk(scratch,onerror=fail):
        for name in names:
            try:
                size += (Path(parent)/name).lstat().st_size
                files += 1
            except FileNotFoundError:
                pass
    return files,size
while True:
    files,size = usage()
    print(json.dumps(dict(ms=time.time_ns()//1000000, cpu=count("cpu.stat")["usage_usec"],
        peak=int((group/"memory.peak").read_text()), ram=int((group/"memory.current").read_text()),
        events=count("memory.events"),swap=int((group/"memory.swap.current").read_text()),
        temp=size,files=files)),flush=True)
    if stop.exists():break
    time.sleep(.2)
