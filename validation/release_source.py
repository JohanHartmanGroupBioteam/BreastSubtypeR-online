"""Prepare only the reviewed image context and an independently approved public package."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.request

DEPLOYMENT = "https://github.com/JohanHartmanGroupBioteam/BreastSubtypeR-online.git"
PACKAGE = "https://github.com/JohanHartmanGroupBioteam/BreastSubtypeR.git"
REVIEWED_RUNTIME = "24477164f2b7ee5cdcd97b84951017ec8272f37a"
REVIEWED_TREE = "e4f7c79b655d35050c8781132cd86a0a28030810"
REVIEWED_PACKAGE = "b8a449c77100af9253da13927555454378832f32"
HISTORICAL_MERGE = "cf04d886b14ea34e33afc8075db03f854a1542a3"
APPROVED_PACKAGE = "435ddf764d239c7483f9506c5c4180b744c2ac05"
PACKAGE_TREE = "07dfa8a7082f39f56c309d9c1b645b699026ae79"
PACKAGE_VERSION = "1.7.1"
ARCHIVE_HASH = "bf901d1d65c5363011cfb76eddddde63d5c1da37ab498b16135c408733f84bd6"
PACKAGE_REPO = "JohanHartmanGroupBioteam/BreastSubtypeR"
API = "https://api.github.com/repos/" + PACKAGE_REPO
RUN_ID = 49288414518
CHECK_ID = 151649140888
WORKFLOW = ".github/workflows/package-validation.yaml"
WORKFLOW_BLOB = "dd64ec1bbb9ad5e50844cc0585e64e0c72a97c0c"
RUNTIME_FILES = (".dockerignore", "Dockerfile", "COPYING", "NOTICE.md", "app.R", "shiny-server.conf",
                 "deps/assets.sha256", "deps/install.sh", "deps/sources.tsv", "deps/verify.R",
                 "hosted/Caddyfile", "hosted/start.sh", "hosted/start-script.sh",
                 "hosted/watch-scratch.py", "hosted/worker.R")
RUNTIME_HASH = "f26770c56191381a37d16e9361bf235cce02b1f0b58be3272b170ea5f1215cd2"
PACKAGE_HASH = "a75ed75037b34506953384b97a533b3acb371b15e55ac1aebb80323ce5e3f5f1"
OBSERVER_FILES = (
    "hosted/package-context.py",
    "validation/release-gate.py",
    "validation/release-layers.py",
    "validation/wait-ready.py",
    "validation/cgroups.py",
    "validation/kernel_limits.py",
    "validation/gateway-canary.py",
    "validation/pilot-browser.py",
    "validation/profile-startup.R",
    "validation/supervisor-stubs.sh",
    "validation/integrated/two_sessions.py",
    "validation/integrated/session-parity.R",
    "validation/integrated/synthetic-ror.R",
    "validation/integrated/browser-requirements.txt",
)
OBSERVER_HASH = "775783bb27c9dfe57112e31338d1a444d3d2356129f5eea6437c8aafa778985f"
PIN = "deps/package.tsv"

def require(ok, reason):
    if not ok:
        raise ValueError(reason)

def git(repo, *args):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    return subprocess.check_output(["git", "--no-replace-objects", "-c", "credential.helper=", "-C", str(repo), *args], env=env)

def runtime_index(repo, revision):
    entries = git(repo, "ls-tree", "-rz", "--full-tree", revision, "--", *RUNTIME_FILES)
    require(hashlib.sha256(entries).hexdigest() == RUNTIME_HASH, "Frozen image input content or mode changed")
    return entries

def verify_pin(data, requested):
    expected = ("package\tversion\tcommit\tarchive_sha256\n"
                f"BreastSubtypeR\t{PACKAGE_VERSION}\t{APPROVED_PACKAGE}\t{ARCHIVE_HASH}\n")
    require(requested == APPROVED_PACKAGE and data == expected.encode(), "Unapproved package source or checksum")


# Independent pins from the approved handoff. No hash of a future activation tree.
MARKER = "hosted/release-approval.json"
APPROVAL = "hosted/distribution-approval.json"
APPROVAL_SHA = "7a11001ea561731002a67649c37c7194faa575fa4239e504c3480dcd9a072442"
MARKER_SHA = "6a904fde5f2bbcb9b3b3d4620515b4b4d0f243a104637f0f87fd873fcf842e6e"
COMPANIONS = (
    ("BreastSubtypeR-Online-1.7.1-Source.zip", 961410728,
     "6610e32eb7874891dd6ec58e7844ec6431042dd58ad262f01bd41c20ae21812b"),
    ("BreastSubtypeR-Online-1.7.1-Notices.zip", 2421803,
     "aef4f5cbfdab577807e1a3984111e1ba06271a05e1c83b6cb3778391d468b084"),
    ("BreastSubtypeR-Online-1.7.1-Pebble-source-notices.zip", 38283438,
     "38dbe31264de0e84abac0310616cfb85c22f4d306e25c29769805956dc3645b6"),
)


def committed_file(root, deployment, name):
    """Check the commit, index and checkout. Never resolve a path from the marker."""
    entry = git(root, "ls-tree", "-z", deployment, "--", name)
    require(re.fullmatch(rb"100644 blob [0-9a-f]{40}\t" + re.escape(name.encode()) + rb"\x00", entry),
            "Expected one ordinary tracked blob: " + name)
    oid = entry.split(b"\t")[0].split()[-1].decode()
    require(git(root, "ls-files", "--stage", "-z", "--", name) == f"100644 {oid} 0\t{name}\0".encode(),
            "Index differs from deployment: " + name)
    path = root / name
    require(not path.parent.is_symlink() and not path.is_symlink() and path.is_file()
            and path.resolve() == root.resolve() / name, "Unsafe checkout path: " + name)
    data = git(root, "cat-file", "blob", oid)
    require(path.read_bytes() == data, "Working bytes differ from deployment: " + name)
    return data


def verify_distribution(root, deployment):
    """Authenticate approval and archive identities only. ZIP delivery needs separate byte checks."""
    require(re.fullmatch("[0-9a-f]{40}", deployment) and
            git(root, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
            == deployment, "Approval requires the exact deployment commit")
    marker = committed_file(root, deployment, MARKER)
    require(hashlib.sha256(marker).hexdigest() == MARKER_SHA and json.loads(marker) == {
        "approved_public_package_commit": APPROVED_PACKAGE, "distribution_review_record": APPROVAL,
        "distribution_review_sha256": APPROVAL_SHA}, "Wrong approval marker")
    data = committed_file(root, deployment, APPROVAL)
    require(hashlib.sha256(data).hexdigest() == APPROVAL_SHA, "Unapproved distribution document")
    record = json.loads(data)
    require(record["decision"] == "approved" and record["maintainer"] == "Emmanouil Sifakis"
            and record["release"] == f"BreastSubtypeR Online {PACKAGE_VERSION}"
            and record["custody"]["status"] == "accepted", "Invalid approval decision")
    require(record["package"] == dict(repository=PACKAGE_REPO, version=PACKAGE_VERSION,
            commit=APPROVED_PACKAGE, tree=PACKAGE_TREE, archive_sha256=ARCHIVE_HASH,
            tree_listing_sha256=PACKAGE_HASH, validation_run=RUN_ID, validation_check=CHECK_ID),
            "Distribution approval belongs to another package")
    dep = record["deployment"]
    require(dep["repository"] == "JohanHartmanGroupBioteam/BreastSubtypeR-online"
            and dep["parent"] == "dadd78bc7d2ca4fd2753252849956c35354dbddf"
            and dep["reviewed_tree"] == "0abe435e6b3ea3b41246ce317e26cea6cdf33638"
            and dep["platform"] == "linux/amd64" and dep["runtime_inputs_sha256"] == RUNTIME_HASH
            and dep["observer_inputs_sha256"] == OBSERVER_HASH
            and dep["dependency_lock_sha256"] == hashlib.sha256(
                committed_file(root, deployment, "deps/sources.tsv")).hexdigest(), "Wrong approved inputs")
    pin_data = committed_file(root, deployment, PIN)
    verify_pin(pin_data, APPROVED_PACKAGE)
    frozen = runtime_index(root, deployment)
    observers = git(root, "ls-tree", "-rz", "--full-tree",
                    deployment, "--", *OBSERVER_FILES)
    require(hashlib.sha256(observers).hexdigest() == OBSERVER_HASH, "Unapproved observer inputs")
    require(record["companion_archives"] == [dict(name=n, bytes=b, sha256=h) for n, b, h in COMPANIONS],
            "Unapproved companion manifest")
    return frozen, pin_data


def clone_devel(root, repo):
    git(root, "clone", "--bare", "--single-branch", "--no-tags", "--branch", "devel", PACKAGE, str(repo))


def verify_source(repo, revision):
    require(revision == APPROVED_PACKAGE, "Unapproved package revision")
    tip = git(repo, "rev-parse", "--verify", "refs/heads/devel").decode().strip()
    require(tip == revision, "Canonical devel moved. A new review is required.")
    tree = git(repo, "rev-parse", revision + "^{tree}").decode().strip()
    require(tree == PACKAGE_TREE, "Unapproved package tree")
    # Full reviewed Git listing including all paths, file modes and blob IDs. No exclusions.
    listing = git(repo, "ls-tree", "-rz", "--full-tree", revision)
    require(hashlib.sha256(listing).hexdigest() == PACKAGE_HASH, "Package content differs")
    description = git(repo, "show", revision + ":DESCRIPTION").decode()
    require(re.findall(r"^Version: (.+)$", description, re.M) == [PACKAGE_VERSION], "Wrong package version")
    require(git(repo, "rev-parse", revision + ":" + WORKFLOW).decode().strip() == WORKFLOW_BLOB,
            "Production workflow changed")


def prepare_package(repo, output, pin_data, requested):
    verify_pin(pin_data, requested)
    verify_source(repo, requested)
    archive = git(repo, "-c", "core.autocrlf=false", "-c", "tar.umask=0022", "archive",
                  "--format=tar", "--prefix=source/", APPROVED_PACKAGE)
    require(hashlib.sha256(archive).hexdigest() == ARCHIVE_HASH, "Package archive differs")
    output.mkdir(parents=True, exist_ok=False)
    (output / "package.tar").write_bytes(archive)


def read_api(path):
    with urllib.request.urlopen(API + path, timeout=25) as response:
        return json.load(response)


def verify_production(run, job, check):
    require(run["repository"]["id"] == 795883616 and run["repository"]["full_name"] == PACKAGE_REPO
            and run["id"] == RUN_ID and run["event"] == "push" and run["head_branch"] == "devel"
            and run["workflow_id"] == 429143443 and run["path"] == WORKFLOW and run["run_attempt"] == 1
            and run["head_commit"]["id"] == APPROVED_PACKAGE and run["head_commit"]["tree_id"] == PACKAGE_TREE,
            "Wrong production run, ref, workflow or tree")
    require(job["run_id"] == RUN_ID and job["id"] == check["id"] == CHECK_ID
            and job["run_attempt"] == 1 and job["head_branch"] == "devel"
            and job["check_run_url"] == f"{API}/check-runs/{CHECK_ID}"
            and check["check_suite"]["id"] == run["check_suite_id"] == 133238276086
            and check["app"]["id"] == 15368, "Wrong production job or check")
    for item in (run, job, check):
        require(item["head_sha"] == APPROVED_PACKAGE and item["status"] == "completed"
                and item["conclusion"] == "success" and item["name"] == "Package validation",
                "Missing or unsuccessful production validation")


def package_receipt():
    return dict(package=APPROVED_PACKAGE, package_version=PACKAGE_VERSION, package_tree=PACKAGE_TREE,
                package_branch="devel", package_runtime_hash=PACKAGE_HASH, package_archive_sha256=ARCHIVE_HASH,
                production_run=RUN_ID, production_check=CHECK_ID, historical_pr273_merge=HISTORICAL_MERGE)


def prepare(root, work):
    deployment, package = os.environ["DEP_SHA"], os.environ["PACKAGE_SHA"]
    run_id = os.environ["GITHUB_RUN_ID"]
    require(all(re.fullmatch("[0-9a-f]{40}", x) for x in (deployment, package))
            and re.fullmatch("[1-9][0-9]*", run_id), "Invalid release identity")
    require(os.environ["GITHUB_SHA"] == deployment and git(root, "rev-parse", "HEAD").decode().strip() == deployment,
            "Dispatch and checkout differ from the proposed deployment")
    require(git(root, "ls-remote", "--exit-code", DEPLOYMENT, "refs/heads/main").split()[0].decode() == deployment,
            "Proposed deployment is not current public main")
    require(not git(root, "status", "--porcelain"), "Release checkout contains uncommitted changes")
    frozen, pin_data = verify_distribution(root, deployment)
    subprocess.run([sys.executable, root/"validation/release-gate.py"], check=True)
    verify_production(read_api(f"/actions/runs/{RUN_ID}"), read_api(f"/actions/jobs/{CHECK_ID}"),
                      read_api(f"/check-runs/{CHECK_ID}"))
    bare = work / "package.git"
    clone_devel(root, bare)
    prepare_package(bare, work / "package-input", pin_data, package)
    context = work / "image-input"
    context.mkdir()
    # Materialize bytes and file modes from Git, excluding the workflow, receipt and observer.
    for row in frozen.rstrip(b"\0").split(b"\0"):
        meta, path = row.split(b"\t")
        mode, kind, blob = meta.split()
        require(kind == b"blob" and mode in (b"100644", b"100755"), "Invalid image input type")
        target = context / path.decode()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(git(root, "cat-file", "blob", blob.decode()))
        target.chmod(int(mode, 8) & 0o777)
    (context/PIN).write_bytes(pin_data)
    (context/PIN).chmod(0o644)
    receipt = dict(distribution_sha256=APPROVAL_SHA, deployment=deployment,
                   deployment_tree=git(root, "rev-parse", "HEAD^{tree}").decode().strip(),
                   reviewed_runtime=REVIEWED_RUNTIME, reviewed_runtime_tree=REVIEWED_TREE, runtime_hash=RUNTIME_HASH,
                   reviewed_observer_hash=OBSERVER_HASH, reviewed_package=REVIEWED_PACKAGE,
                   **package_receipt(), run=run_id,
                   tag=f"v{PACKAGE_VERSION}-{package[:12]}-{deployment}-r{run_id}")
    (work/"source.json").write_text(json.dumps(receipt, indent=2) + "\n")

if __name__ == "__main__":
    prepare(Path.cwd(), Path(sys.argv[1]))
