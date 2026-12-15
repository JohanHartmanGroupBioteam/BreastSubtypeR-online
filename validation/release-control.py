"""Seal the tested receipt, bind the human decision to it, and guard a new GHCR tag."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from release_source import (OBSERVER_HASH, PACKAGE_HASH, PACKAGE_VERSION, REVIEWED_PACKAGE,
                            REVIEWED_RUNTIME, REVIEWED_TREE, RUNTIME_HASH, package_receipt)

sys.path.insert(0, str(Path(__file__).resolve().parent / "task04b"))
from suite import verify as verify_contract

REPOSITORY = "JohanHartmanGroupBioteam/BreastSubtypeR-online"
IMAGE = "johanhartmangroupbioteam/breastsubtyper-online"

def require(ok, reason):
    if not ok:
        raise ValueError(reason)

def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def read(path):
    return json.loads(path.read_text(encoding="utf8"))

def phrase(run, checksum, root):
    return f"PUBLISH {run} {checksum} {root}"

def check_receipt(doc, env):
    source, identity = doc["source"], doc["image"]
    require(env["GITHUB_REPOSITORY"] == REPOSITORY and env["GITHUB_REF"] == "refs/heads/main"
            and env["GITHUB_RUN_ATTEMPT"] == "1", "Wrong repository, branch or attempted rerun")
    deployment, package, run = source["deployment"], source["package"], source["run"]
    require(re.fullmatch("[0-9a-f]{40}", deployment) and re.fullmatch("[0-9a-f]{40}", package)
            and re.fullmatch("[1-9][0-9]*", run), "Invalid source identities")
    require(deployment == env["DEP_SHA"] == env["GITHUB_SHA"] and package == env["PACKAGE_SHA"]
            and run == env["GITHUB_RUN_ID"], "Receipt from a different decision or run")
    require((source["reviewed_runtime"], source["reviewed_runtime_tree"], source["reviewed_package"],
             source["runtime_hash"], source["reviewed_observer_hash"], source["package_runtime_hash"]) ==
            (REVIEWED_RUNTIME, REVIEWED_TREE, REVIEWED_PACKAGE, RUNTIME_HASH, OBSERVER_HASH, PACKAGE_HASH)
            and all(re.fullmatch("[0-9a-f]{40}", source[k]) for k in ("deployment_tree","package_tree"))
            and re.fullmatch("[0-9a-f]{64}", source["package_archive_sha256"]), "Incomplete source evidence")
    require(all(source.get(key) == value for key, value in package_receipt().items()),
            "Receipt does not match the authorized package and production validation")
    require(doc["repository"] == REPOSITORY and source["tag"] == f"v{PACKAGE_VERSION}-{package[:12]}-{deployment}-r{run}",
            "Wrong release tag")
    require(re.fullmatch("[0-9a-f]{64}", identity["archive_sha256"])
            and all(re.fullmatch("sha256:[0-9a-f]{64}", identity[k])
                    for k in ("root_digest","platform_digest","config_digest")), "Invalid OCI identity")
    verify_contract(doc["stages"], identity, source)

def output(name, value):
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as f:
        print(f"{name}={value}", file=f)

def seal(work):
    receipt = {"repository": REPOSITORY, "source": read(work/"source.json"), "image": read(work/"identity.json"),
               "stages": read(work/"evidence.json")}
    check_receipt(receipt, os.environ)
    identity, source = receipt["image"], receipt["source"]
    require(sha(work/"release.oci.tar") == identity["archive_sha256"], "Archive changed during validation")
    dst = work/"handoff"/"receipt.json"
    dst.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf8")
    checksum = sha(dst)
    output("receipt_sha", checksum)
    output("root_digest", identity["root_digest"])
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf8") as f:
        print("## Validated archive awaiting a publication decision\n", file=f)
        for k, v in {"package": source["package"], "deployment": source["deployment"], **identity,
                     "receipt_sha256": checksum}.items():
            print(f"- {k} \u0060{v}\u0060", file=f)
        print("\nTo authorize this archive, paste this exact comment in the protected deployment review.\n",
              phrase(source["run"], checksum, identity["root_digest"]), sep="\n", file=f)

def approval(rows, run, checksum, root, reviewers):
    require(re.fullmatch("[0-9a-f]{64}", checksum) and re.fullmatch("sha256:[0-9a-f]{64}", root)
            and re.fullmatch("[1-9][0-9]*", run), "Missing validation outputs")
    wanted = phrase(run, checksum, root)
    allowed = {s.strip().lower() for s in reviewers.split(",") if s.strip()}
    require(bool(allowed), "No named publication approvers configured")
    for row in rows:
        account = row.get("user") or {}
        envs = row.get("environments") or []
        if (row.get("state") == "approved" and (row.get("comment") or "").strip() == wanted
                and account.get("type") == "User" and account.get("login", "").lower() in allowed
                and any(e and e.get("name") == "ghcr-release" for e in envs)):
            return account["login"]
    raise ValueError("No named human explicitly approved this run and receipt in ghcr-release")

def check_approval():
    env = os.environ
    require(env["GITHUB_REPOSITORY"] == REPOSITORY and env["GITHUB_REF"] == "refs/heads/main"
            and env["GITHUB_RUN_ATTEMPT"] == "1" and re.fullmatch("[1-9][0-9]*", env["GITHUB_RUN_ID"])
            and re.fullmatch("[1-9][0-9]*", env["ARTIFACT_ID"]), "Invalid promotion context")
    url = f"https://api.github.com/repos/{REPOSITORY}/actions/runs/{env['GITHUB_RUN_ID']}/approvals"
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + env["READ_APPROVAL_TOKEN"],
                                              "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=20) as response:
        reviewer = approval(json.load(response), env["GITHUB_RUN_ID"], env["RECEIPT_SHA"], env["ROOT_DIGEST"],
                            env["RELEASE_APPROVERS"])
    print("Explicit archive approval verified for", reviewer)

def transfer(work):
    f = work/"handoff"/"receipt.json"
    require(sha(f) == os.environ["RECEIPT_SHA"], "Transferred receipt differs from the validated receipt")
    doc = read(f)
    check_receipt(doc, os.environ)
    require(doc["image"]["root_digest"] == os.environ["ROOT_DIGEST"]
            and sha(work/"release.oci.tar") == doc["image"]["archive_sha256"], "Transferred archive differs")
    print("PASS archive handoff matches approval and complete validation")

def absent(status, body):
    errors = body.get("errors", [])
    require(status == 404 and errors and all(e.get("code") in {"NAME_UNKNOWN","MANIFEST_UNKNOWN"} for e in errors),
            f"Tag exists or its absence is unverified (HTTP {status})")

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None

def require_unused(tag):
    require(re.fullmatch(r"v1\.7\.1-435ddf764d23-[0-9a-f]{40}-r[1-9][0-9]*", tag), "Invalid destination tag")
    http = urllib.request.build_opener(NoRedirect)
    basic = base64.b64encode((os.environ["GITHUB_ACTOR"] + ":" + os.environ["GHCR_TOKEN"]).encode()).decode()
    query = urllib.parse.urlencode({"service":"ghcr.io", "scope":f"repository:{IMAGE}:pull,push"})
    req = urllib.request.Request("https://ghcr.io/token?" + query, headers={"Authorization":"Basic " + basic})
    with http.open(req, timeout=20) as response:
        token = json.load(response)["token"]
    url = f"https://ghcr.io/v2/{IMAGE}/manifests/{tag}"
    accept = ", ".join(("application/vnd.oci.image.index.v1+json", "application/vnd.oci.image.manifest.v1+json",
                        "application/vnd.docker.distribution.manifest.list.v2+json",
                        "application/vnd.docker.distribution.manifest.v2+json"))
    req = urllib.request.Request(url, headers={"Authorization":"Bearer " + token, "Accept":accept})
    try:
        with http.open(req, timeout=20) as response:
            absent(response.status, {})
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise ValueError(f"Cannot establish tag absence (HTTP {exc.code})") from None
        absent(exc.code, json.load(exc))

if __name__ == "__main__":
    action = sys.argv[1]
    if action == "seal":
        seal(Path(os.environ["DISK"]))
    elif action == "authorize":
        check_approval()
    elif action == "transfer":
        transfer(Path(os.environ["DISK"]))
    elif action == "unused":
        require_unused(sys.argv[2])
    else:
        raise SystemExit("Unknown release action")
