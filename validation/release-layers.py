"""Review the additions above the pinned base, including files removed in later layers."""
import json, re, sys, tarfile
from pathlib import Path, PurePosixPath

archive, base_json, image_json = map(Path,sys.argv[1:])
base=json.loads(base_json.read_text())[0]
image=json.loads(image_json.read_text())[0]
base_layers=base["RootFS"]["Layers"]
if image["RootFS"]["Layers"][:len(base_layers)]!=base_layers:
    raise SystemExit("Base layer identity mismatch")
def check(member):
    path=PurePosixPath(member.name)
    if path.is_absolute() or ".." in path.parts:raise SystemExit("Unexpected layer path")
    if (".git" in path.parts or path.name in ("package.tar","overlay.tar",".env","auth.json","candidate.bundle")
            or path.suffix.lower() in (".bundle",".mbox",".pem",".key") or "bsr-results" in path.parts
            or ("breastsubtyper" in str(path).lower() and path.name.endswith((".tar.gz",".zip")))
            or (path.parts[:2]==("var","log") and member.isfile() and member.size)):
        raise SystemExit("Unexpected private, source, credential or log material; inspect offline.")
config=image["Config"]
if config["User"]!="1000:1000" or config.get("Entrypoint")!=["/bin/bash","/opt/bsr/hosted/start.sh"] or config.get("Cmd") not in (None,[]) or not config.get("Healthcheck"):
    raise SystemExit("Unexpected launch configuration")
if any(re.search(r"(?i)(TOKEN|PASSWORD|SECRET|CREDENTIAL)=",value) for value in config.get("Env",[])):
    raise SystemExit("Unexpected credential-like image environment")
with tarfile.open(archive,"r:") as saved:
    manifests=json.load(saved.extractfile("manifest.json"))
    manifest,=manifests
    layers=manifest["Layers"]
    if len(layers)!=len(image["RootFS"]["Layers"]):raise SystemExit("Incomplete layer list")
    scanned=0
    for layer in layers[len(base_layers):]:
        with tarfile.open(fileobj=saved.extractfile(layer),mode="r|*") as members:
            for member in members:
                check(member)
                scanned+=1
print("PASS",len(base_layers),"pinned base layers;",len(layers)-len(base_layers),"application layers;",scanned,"entries")
