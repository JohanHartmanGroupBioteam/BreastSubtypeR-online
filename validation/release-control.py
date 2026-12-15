"""Seal the tested receipt, bind the human decision to it, and guard a new GHCR tag."""
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from release_source import (APPROVAL_SHA, APPROVED_PACKAGE, git, verify_distribution,
                            OBSERVER_HASH, PACKAGE_HASH, PACKAGE_VERSION, REVIEWED_PACKAGE,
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
    require(source["distribution_sha256"] == APPROVAL_SHA and source["deployment_tree"] ==
            git(Path.cwd(), "rev-parse", "--verify", deployment + "^{tree}").decode().strip(),
            "Receipt approval or deployment tree differs")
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
    check_build_record(doc["build_authorization"], env)
    verify_contract(doc["stages"], identity, source)

def output(name, value):
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf8") as f:
        print(f"{name}={value}", file=f)

def seal(work):
    receipt = {"repository": REPOSITORY, "source": read(work/"source.json"),
               "build_authorization": json.loads(os.environ["BUILD_AUTHORIZATION"]), "image": read(work/"identity.json"),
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
    require(allowed == {MAINTAINER}, "Expected sole publication maintainer")
    for row in rows:
        account = row.get("user") or {}
        envs = row.get("environments") or []
        if (row.get("state") == "approved" and (row.get("comment") or "").strip() == wanted
                and maintainer(account)
                and any(e and e.get("name") == "ghcr-release" for e in envs)):
            return account["login"]
    raise ValueError("No named human explicitly approved this run and receipt in ghcr-release")

def read_review_api(path):
    url = f"https://api.github.com/repos/{REPOSITORY}/{path}"
    request = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + os.environ["READ_APPROVAL_TOKEN"],
        "Accept": "application/vnd.github+json"})
    with urllib.request.build_opener(NoRedirect).open(request, timeout=20) as response:
        require(response.status == 200 and not response.headers.get("Link"), "Incomplete review data")
        return json.load(response)


MAINTAINER = "sifakise"
MAINTAINER_ID = 29406706
REPO_ID = 1473700865


def maintainer(account):
    return (account["type"] == "User" and account["login"].lower() == MAINTAINER
            and type(account["id"]) is int and account["id"] == MAINTAINER_ID)


def protection(name):
    """Only the pinned individual can review. Unknown protection state is a stop."""
    path = "environments/" + name
    env = read_review_api(path)
    require(env["name"] == name and type(env["id"]) is int and env["id"] > 0
            and env["can_admins_bypass"] is False, "Unprotected environment or admin bypass")
    policy = env["deployment_branch_policy"]
    require(policy["protected_branches"] is False and policy["custom_branch_policies"] is True,
            "Expected selected deployment branches")
    rules = read_review_api(path + "/deployment-branch-policies")
    require(rules["total_count"] == 1 and
            [(r["type"], r["name"]) for r in rules["branch_policies"]] == [("branch", "main")],
            "Only the main branch may deploy")
    reviewers, = [r for r in env["protection_rules"] if r["type"] == "required_reviewers"]
    item, = reviewers["reviewers"]
    require(reviewers["prevent_self_review"] is False and item["type"] == "User"
            and maintainer(item["reviewer"]), "Expected sole maintainer review")
    return env["id"]


def decision(name, rows, wanted):
    env_id = protection(name)
    matches = [row for row in rows if any(e["name"] == name for e in row["environments"])]
    require(len(matches) == 1, "Exactly one decision required for " + name)
    row = matches[0]
    target, = row["environments"]
    require(target["id"] == env_id and row["state"] == "approved" and maintainer(row["user"])
            and row["comment"] == wanted, "Missing exact maintainer authorization")
    return dict(environment=name, environment_id=env_id, state="approved", comment=wanted,
                login=MAINTAINER, user_id=MAINTAINER_ID)


def build_phrase(env):
    return f"BUILD {env['GITHUB_RUN_ID']} {env['DEP_SHA']} {env['PACKAGE_SHA']}"


def check_approval(build=False):
    env = os.environ
    run, deployment, package = env["GITHUB_RUN_ID"], env["DEP_SHA"], env["PACKAGE_SHA"]
    require(env["GITHUB_REPOSITORY"] == REPOSITORY and env["GITHUB_REPOSITORY_ID"] == str(REPO_ID)
            and env["GITHUB_REF"] == "refs/heads/main" and env["GITHUB_REF_PROTECTED"] == "true"
            and env["GITHUB_EVENT_NAME"] == "workflow_dispatch"
            and env["GITHUB_RUN_ATTEMPT"] == "1" and re.fullmatch("[1-9][0-9]*", run)
            and env["GITHUB_WORKFLOW_REF"] == REPOSITORY + "/.github/workflows/publish.yml@refs/heads/main"
            and env["GITHUB_SHA"] == env["GITHUB_WORKFLOW_SHA"] == env["APPROVED_DEPLOYMENT"] == deployment
            and env["PUBLIC_REPO"] == "true" and package == APPROVED_PACKAGE, "Invalid release context")
    require(env["GITHUB_ACTOR_ID"] == str(MAINTAINER_ID)
            and env["GITHUB_ACTOR"].lower() == env["GITHUB_TRIGGERING_ACTOR"].lower() == MAINTAINER,
            "Unauthorized dispatcher")
    verify_distribution(Path.cwd(), deployment)
    path = f"actions/runs/{run}"
    detail = read_review_api(path)
    require(detail["id"] == int(run) and detail["run_attempt"] == 1
            and detail["event"] == "workflow_dispatch" and detail["head_sha"] == deployment
            and detail["head_branch"] == "main" and detail["repository"]["id"] == REPO_ID
            and detail["path"] == ".github/workflows/publish.yml"
            and maintainer(detail["actor"]) and maintainer(detail["triggering_actor"]),
            "Wrong dispatch metadata")
    rows = read_review_api(path + "/approvals")
    require(len(rows) == (1 if build else 2), "Missing, duplicate or unexpected decisions")
    build_row = decision("ghcr-build", rows, build_phrase(env))
    audit = dict(repository=REPOSITORY, repository_id=REPO_ID, dispatcher=MAINTAINER,
                 dispatcher_id=MAINTAINER_ID, run=run, attempt=1, deployment=deployment,
                 package=package, build=build_row)
    if not build:
        require(re.fullmatch("[1-9][0-9]*", env["ARTIFACT_ID"]), "Invalid promotion artifact")
        receipt, root = env["RECEIPT_SHA"], env["ROOT_DIGEST"]
        require(env["RELEASE_APPROVERS"].lower() == MAINTAINER, "Unexpected publication allowlist")
        release = decision("ghcr-release", rows, phrase(run, receipt, root))
        require(release["environment_id"] != build_row["environment_id"], "Shared approval environment")
        approval(rows, run, receipt, root, env["RELEASE_APPROVERS"])
        audit.update(publication=release, artifact_id=env["ARTIFACT_ID"], receipt_sha256=receipt,
                     root_digest=root)
    return audit


def record_approval(build):
    audit = check_approval(build)
    audit["observed_utc"] = datetime.now(timezone.utc).isoformat()
    value = json.dumps(audit, sort_keys=True, separators=(",", ":"))
    if build:
        output("authorization", value)
    else:
        with (Path(os.environ["DISK"]) / "approvals.json").open("x", encoding="utf8") as f:
            f.write(value + "\n")
    print("Verified release decision", value)


def check_build_record(audit, env):
    row = audit["build"]
    require(audit["repository"] == REPOSITORY and audit["repository_id"] == REPO_ID
            and audit["dispatcher"] == MAINTAINER and audit["dispatcher_id"] == MAINTAINER_ID
            and audit["run"] == env["GITHUB_RUN_ID"] and audit["attempt"] == 1 and env["GITHUB_RUN_ATTEMPT"] == "1"
            and audit["deployment"] == env["DEP_SHA"] and audit["package"] == env["PACKAGE_SHA"]
            and row["environment"] == "ghcr-build" and type(row["environment_id"]) is int
            and row["environment_id"] > 0 and row["state"] == "approved"
            and row["login"] == MAINTAINER and row["user_id"] == MAINTAINER_ID
            and row["comment"] == build_phrase(env)
            and datetime.fromisoformat(audit["observed_utc"]).tzinfo == timezone.utc,
            "Build approval differs from this run")


def transfer(work):
    f = work/"handoff"/"receipt.json"
    require(sha(f) == os.environ["RECEIPT_SHA"], "Transferred receipt differs from the validated receipt")
    doc = read(f)
    check_receipt(doc, os.environ)
    require(doc["image"]["root_digest"] == os.environ["ROOT_DIGEST"]
            and sha(work/"release.oci.tar") == doc["image"]["archive_sha256"], "Transferred archive differs")
    audit = read(work/"approvals.json")
    check_build_record(audit, os.environ)
    require(audit["build"] == doc["build_authorization"]["build"]
            and audit["receipt_sha256"] == os.environ["RECEIPT_SHA"]
            and audit["root_digest"] == os.environ["ROOT_DIGEST"]
            and audit["artifact_id"] == os.environ["ARTIFACT_ID"]
            and audit["publication"]["environment"] == "ghcr-release"
            and audit["publication"]["environment_id"] != audit["build"]["environment_id"]
            and audit["publication"]["state"] == "approved"
            and audit["publication"]["user_id"] == MAINTAINER_ID
            and audit["publication"]["login"] == MAINTAINER
            and audit["publication"]["comment"] == phrase(audit["run"], audit["receipt_sha256"], audit["root_digest"]),
            "Promotion differs from approved handoff")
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
    elif action == "verify-build":
        check_build_record(json.loads(os.environ["BUILD_AUTHORIZATION"]), os.environ)
    elif action == "authorize-build":
        record_approval(True)
    elif action == "authorize":
        record_approval(False)
    elif action == "transfer":
        transfer(Path(os.environ["DISK"]))
    elif action == "unused":
        require_unused(sys.argv[2])
    else:
        raise SystemExit("Unknown release action")
