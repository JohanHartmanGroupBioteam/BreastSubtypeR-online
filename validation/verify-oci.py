"""Verify one exported OCI layout, its AMD64 image and the attached build provenance."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tarfile

INDEX = "application/vnd.oci.image.index.v1+json"
MANIFEST = "application/vnd.oci.image.manifest.v1+json"
CONFIG = "application/vnd.oci.image.config.v1+json"
BASE = "sha256:e1d27def9a616b1af71997f9e7fde05591328042ad10eebf118b460ffafe9a5b"

def require(ok, message):
    if not ok:
        raise ValueError(message)

def digest_bytes(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()

def archive_hash(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def inspect_archive(path, root, config, source=None):
    require(all(re.fullmatch(r"sha256:[0-9a-f]{64}", v) for v in (root, config)), "Invalid expected digest")
    with tarfile.open(path, "r:") as archive:
        files = {}
        for member in archive:
            name = member.name.removeprefix("./")
            if member.isdir():
                continue
            require(member.isfile() and name not in files, "Duplicate or non-file OCI member")
            files[name] = member

        def read_json(name):
            require(files[name].size <= 16 * 1024**2, "Oversized OCI metadata")
            return archive.extractfile(files[name]).read()

        def blob(desc, *, parse=True):
            key = desc["digest"]
            require(re.fullmatch(r"sha256:[0-9a-f]{64}", key), "Invalid blob digest")
            name = "blobs/sha256/" + key[7:]
            require(files[name].size == desc["size"], "Blob size mismatch")
            if parse:
                data = read_json(name)
                require(digest_bytes(data) == key, "Metadata digest mismatch")
                return json.loads(data)
            with archive.extractfile(files[name]) as stream:
                require(hashlib.file_digest(stream, "sha256").hexdigest() == key[7:], "Layer digest mismatch")

        require(json.loads(read_json("oci-layout"))["imageLayoutVersion"] == "1.0.0", "Invalid OCI layout")
        raw_layout = read_json("index.json")
        index = json.loads(raw_layout)
        require(index["schemaVersion"] == 2, "Invalid layout index")
        if digest_bytes(raw_layout) != root:
            desc, = index["manifests"]
            require(desc["digest"] == root and desc["mediaType"] == INDEX, "OCI entry does not select the built root")
            index = blob(desc)
        require(index.get("mediaType") == INDEX and index["schemaVersion"] == 2, "Expected a provenance-bearing index")
        target, = [d for d in index["manifests"] if d.get("platform", {}).get("os") == "linux"
                   and d["platform"].get("architecture") == "amd64"]
        require(target["mediaType"] == MANIFEST, "Unexpected platform descriptor")
        manifest = blob(target)
        require(manifest["schemaVersion"] == 2 and manifest["mediaType"] == MANIFEST and
                manifest["config"]["mediaType"] == CONFIG and manifest["config"]["digest"] == config,
                "Imported Docker config ID differs from the platform image")
        cfg = blob(manifest["config"])
        layers = manifest["layers"]
        require(cfg["os"] == "linux" and cfg["architecture"] == "amd64" and cfg["rootfs"]["type"] == "layers"
                and layers and len(layers) == len(cfg["rootfs"]["diff_ids"]), "Invalid AMD64 config or layers")
        for layer in layers:
            require(layer["mediaType"].startswith("application/vnd.oci.image.layer.v1.tar")
                    and "urls" not in layer, "Unexpected or external image layer")
            blob(layer, parse=False)
        if source is not None:
            labels = cfg["config"]["Labels"]
            expected = {"org.opencontainers.image.revision": source["deployment"],
                        "org.opencontainers.image.base.digest": BASE,
                        "org.breastsubtyper.package.revision": source["package"],
                        "org.breastsubtyper.package.tree": source["package_tree"],
                        "org.opencontainers.image.version": "1.7.1"}
            require(all(labels.get(k) == v for k,v in expected.items()), "Incorrect image source labels")
        provenance = False
        for d in index["manifests"]:
            if d == target:
                continue
            attrs = d.get("annotations", {})
            require(d["mediaType"] == MANIFEST and attrs.get("vnd.docker.reference.type") == "attestation-manifest"
                    and attrs.get("vnd.docker.reference.digest") == target["digest"], "Unrelated release descriptor")
            att = blob(d)
            blob(att["config"])
            for layer in att["layers"]:
                require(layer["mediaType"] == "application/vnd.in-toto+json", "Unexpected attestation type")
                statement = blob(layer)
                require(any(s.get("digest", {}).get("sha256") == target["digest"][7:]
                            for s in statement.get("subject", [])), "Unbound attestation subject")
                if statement.get("predicateType") in ("https://slsa.dev/provenance/v0.2", "https://slsa.dev/provenance/v1"):
                    provenance = True
        require(provenance, "Missing build provenance for the selected platform")
    return dict(archive_sha256=archive_hash(path), root_digest=root,
                platform_digest=target["digest"], config_digest=config)

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("archive", type=Path)
    p.add_argument("metadata", type=Path)
    p.add_argument("tested_config")
    p.add_argument("--source", type=Path)
    p.add_argument("--record", type=Path)
    args = p.parse_args()
    meta = json.loads(args.metadata.read_text())
    source = json.loads(args.source.read_text()) if args.source else None
    identity = inspect_archive(args.archive, meta["containerimage.digest"], args.tested_config, source)
    if args.record:
        args.record.write_text(json.dumps(identity, indent=2) + "\n")
    print("PASS archive checksum, root, platform, imported config, layers and provenance")
