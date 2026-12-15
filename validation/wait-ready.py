"""Require a successful HTTP response containing the application title before the deadline."""
import argparse,time
from urllib.request import urlopen
def wait_ready(url,seconds):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        try:
            with urlopen(url,timeout=min(2,max(.1,end-time.monotonic()))) as response:
                if response.status==200 and b"iBreastSubtypeR" in response.read(262144):
                    return
        except OSError:
            pass
        time.sleep(.1)
    raise TimeoutError("Hosted application did not become ready")
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--seconds",type=float,default=90)
    args=p.parse_args()
    wait_ready("http://127.0.0.1:3838/",args.seconds)
