"""Bind the tested Docker configuration and the build attestation to one OCI index."""
import hashlib
import json
from pathlib import Path
import sys
import tarfile

archive, metadata, tested_config = sys.argv[1:]
root_digest = json.loads(Path(metadata).read_text())["containerimage.digest"]
with tarfile.open(archive, "r:") as tar:
    def blob(digest):
        algorithm, hex_digest = digest.split(":", 1)
        if algorithm != "sha256":
            raise ValueError("Unsupported digest algorithm")
        raw = tar.extractfile("blobs/sha256/" + hex_digest).read()
        if hashlib.sha256(raw).hexdigest() != hex_digest:
            raise ValueError("OCI blob digest mismatch")
        return json.loads(raw)

    index = blob(root_digest)
    images = index["manifests"]
    targets = [d for d in images if d.get("platform", {}).get("architecture") == "amd64"
               and d["platform"].get("os") == "linux"]
    if len(targets) != 1 or blob(targets[0]["digest"])["config"]["digest"] != tested_config:
        raise ValueError("Tested image ID differs from the release platform configuration")
    subject = targets[0]["digest"]
    verified = False
    for item in images:
        if item.get("annotations", {}).get("vnd.docker.reference.digest") != subject:
            continue
        for layer in blob(item["digest"])["layers"]:
            if layer.get("mediaType") != "application/vnd.in-toto+json":
                continue
            statement = blob(layer["digest"])
            verified |= statement.get("predicateType", "").startswith("https://slsa.dev/provenance/") and any(
                s.get("digest", {}).get("sha256") == subject.split(":")[1] for s in statement.get("subject", [])
            )
    if not verified:
        raise ValueError("The release index lacks build provenance for the tested AMD64 manifest")
print("PASS: tested config, AMD64 manifest and SLSA provenance match the release index")
