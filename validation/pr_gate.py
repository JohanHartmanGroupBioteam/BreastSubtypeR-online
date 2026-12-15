"""Read-only admission of the reviewed inactive integration. No GitHub token."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

REPO = "JohanHartmanGroupBioteam/BreastSubtypeR-online"
ID = 1473700865
USER = "sifakise"
UID = 29406706
BASE = "dadd78bc7d2ca4fd2753252849956c35354dbddf"
FIRST = "edced45d65b9735ab38a2a0315c8c98b0cdabb50"
TIP = "75f230de8fd5b19ce15eb769c65ba64373aa57c0"
TREE = "0d420d705b5db874ec2e05f8fb228c0981b532a8"
WORKFLOW = ".github/workflows/online-pr.yml"
GATE = "validation/pr_gate.py"
TESTS = "validation/pr_regression.py"
FILES = [WORKFLOW, GATE, TESTS]
PROBE = ".github/workflows/online-approval-probe.yml"
JOBS = ("online-reviewed-tree", "online-offline-regression")
BRANCH = "codex/online-pr-checks"
MESSAGE = b"Verify the reviewed Online integration and offline release controls\n"
IDENT = b"Emmanouil Sifakis <emmanouil.sifakis@ki.se>"
PINS = {
    "deps/package.tsv": "167cde9c143306932a6843793f440254f2d331912bbecfcdbe54d13a16ea346a",
    "deps/sources.tsv": "b2a406a56a9fca964bea92d3a89580e573ed30528e736fb82ef37dcab2a21446",
    "hosted/distribution-approval.json": "7a11001ea561731002a67649c37c7194faa575fa4239e504c3480dcd9a072442",
    "hosted/release-approval.json": "6a904fde5f2bbcb9b3b3d4620515b4b4d0f243a104637f0f87fd873fcf842e6e",
    "validation/task04b/expected.json": "5a01c777e66c4036b22d0922bb3fccd293b3879927c52ce0003d3718df9cc39f",
    "proposals/publish.yml": "110125336fd0cddfb253a107e49fb8fe0c4dc18aca0062eceb44216233a09b4c",
}
GROUPS = [
    (["hosted"], "c907fb082cb6e2af9ddb3b1d6e8dcf4c6baf65d57103065f966a160dc6aee063"),
    (["validation/task04b", "validation/integrated", "app.R"],
     "ce945a0013cf1bdce19cecefe87ccedc6a7fe254cdfe0b2bfccefb97c6d99a24"),
    (["proposals/publish.yml", "validation/release-control.py", "validation/release_source.py"],
     "e43dfd28b6e80905940cf0c63b5ad05e9a24a57db9ee22466cd1fcbe60f38d34"),
]


def require(test, reason):
    if not test:
        raise ValueError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def git(*args, data=None):
    return subprocess.check_output(["git", "--no-replace-objects",
                                    "--no-optional-locks", *args], input=data)


def text(*args):
    return git(*args).decode().strip()


def actor(a):
    return (a["type"], a["id"], a["login"]) == ("User", UID, USER)


def repository(r):
    return (r["id"], r["full_name"], r["private"]) == (ID, REPO, False)


def event(e, env):
    p = e["pull_request"]
    num = str(e["number"])
    require(re.fullmatch("[1-9][0-9]*", num) and e["number"] == p["number"]
            and e["action"] in ("opened", "synchronize", "reopened", "ready_for_review")
            and p["state"] == "open" and not p["draft"], "Wrong PR")
    require(all(repository(x) for x in (e["repository"], p["head"]["repo"], p["base"]["repo"]))
            and actor(p["user"]) and actor(e["sender"]), "Wrong repository or author")
    require(p["head"]["ref"] == BRANCH and p["base"]["ref"] == "main"
            and re.fullmatch("[0-9a-f]{40}", p["base"]["sha"]), "Wrong integration refs")
    head, merge = p["head"]["sha"], env["GITHUB_SHA"]
    require(all(re.fullmatch("[0-9a-f]{40}", x) for x in (head, merge)), "Invalid object ID")
    expected = dict(GITHUB_REPOSITORY=REPO, GITHUB_REPOSITORY_ID=str(ID),
                    GITHUB_EVENT_NAME="pull_request", GITHUB_REF=f"refs/pull/{num}/merge",
                    GITHUB_ACTOR=USER, GITHUB_TRIGGERING_ACTOR=USER, GITHUB_ACTOR_ID=str(UID),
                    GITHUB_RUN_ATTEMPT="1", GITHUB_HEAD_REF=BRANCH, GITHUB_BASE_REF="main")
    require(all(env[k] == v for k, v in expected.items()) and env["GITHUB_JOB"] in JOBS,
            "Wrong execution context")
    return p["base"]["sha"], head, merge


def attribution(raw, parent, tree, expected):
    header, body = raw.split(b"\n\n", 1)
    lines = header.split(b"\n")
    require(len(lines) == 4 and lines[:2] == [b"tree " + tree.encode(), b"parent " + parent.encode()],
            "Not the approved linear commit")
    for role, line in zip((b"author", b"committer"), lines[2:]):
        require(re.fullmatch(role + b" " + re.escape(IDENT) + rb" [0-9]+ [+-][0-9]{4}", line),
                "Incorrect attribution")
    require(digest(body) == expected and not git("interpret-trailers", "--parse", data=body),
            "Wrong message or trailers")


def history(head, candidate):
    require(text("rev-list", "--reverse", BASE + ".." + head).splitlines() == [FIRST, TIP, head],
            "Unexpected outgoing range")
    for oid, parent, tree, message in (
        (FIRST, BASE, "8ef69bb46e0d3196bce0b9e74c58ded4ba964c30",
         "d916749e9a5e02bfea248bbc007c8549ee67435cb09aa6abac1e172279ac6d14"),
        (TIP, FIRST, TREE, "f8e0f83e46b27f46366da930811d6969ad2ca0819b5645b649154f4475009819"),
        (head, TIP, candidate, digest(MESSAGE)),
    ):
        attribution(git("cat-file", "commit", oid), parent, tree, message)


def projection(rev):
    require(text("rev-parse", TIP + "^{tree}") == TREE, "Accepted tree")
    require(text("diff", "--no-renames", "--name-status", TIP, rev).splitlines()
            == ["A\t" + n for n in FILES], "Unexpected paths")
    for name in FILES:
        require(text("ls-tree", rev, "--", name).startswith("100644 blob "), "Invalid file mode")
    for name, pin in PINS.items():
        require(digest(git("show", rev + ":" + name)) == pin, "Changed pin " + name)
    for paths, pin in GROUPS:
        require(digest(git("ls-tree", "-rz", "--full-tree", rev, "--", *paths)) == pin,
                "Changed release group")
    return text("rev-parse", rev + "^{tree}")


def probe_change(parent, head):
    # Prevent bootstrap deadlock. A later, separately approved probe may be
    # added or retired. Neither the checks nor release controls may move.
    git("merge-base", "--is-ancestor", TIP, parent)
    require(text("rev-list", "--reverse", parent + ".." + head) == head, "One probe commit only")
    for rev in (parent, head):
        changed = text("diff", "--no-renames", "--name-only", TIP, rev).splitlines()
        require(changed in [sorted(FILES), sorted(FILES + [PROBE])], "Unexpected post-bootstrap paths")
    require(text("diff", "--name-only", parent, head).splitlines() == [PROBE], "Probe only")
    status = text("diff", "--name-status", parent, head)
    require(status in ("A\t" + PROBE, "D\t" + PROBE), "Only add or retire probe")
    add = status.startswith("A")
    require(text("ls-tree", head if add else parent, "--", PROBE).startswith("100644 blob "),
            "Probe must be regular")
    candidate = text("rev-parse", head + "^{tree}")
    verb = "Add" if add else "Retire"
    message = (verb + " the non-building Online approval probe\n").encode()
    attribution(git("cat-file", "commit", head), parent, candidate, digest(message))
    return candidate


def binding(parent, head, merge):
    # All refs were fetched together from the fixed public origin. No fork remote.
    for ref, oid in (("main", parent), ("branch", head), ("head", head),
                     ("merge", merge), ("approved", head)):
        require(text("rev-parse", "--verify", "refs/check/" + ref) == oid, "Stale " + ref)
    require(text("rev-list", "-1", "--parents", merge).split() == [merge, parent, head],
            "Incorrect test merge parents")
    if parent == BASE:
        candidate = projection(head)
        history(head, candidate)
    else:
        candidate = probe_change(parent, head)
    require(text("rev-parse", merge + "^{tree}") == candidate, "Incorrect test merge tree")
    return candidate


def evidence(revision):
    # This checkout is created only after the authorized tree has been proven.
    sys.path.insert(0, str(Path.cwd() / "validation"))
    import release_source as source
    runtime, pin = source.verify_distribution(Path.cwd(), revision)
    require(len(runtime.rstrip(b"\0").split(b"\0")) == 15 and len(source.OBSERVER_FILES) == 14
            and digest(runtime) == "f26770c56191381a37d16e9361bf235cce02b1f0b58be3272b170ea5f1215cd2"
            and source.OBSERVER_HASH == "775783bb27c9dfe57112e31338d1a444d3d2356129f5eea6437c8aafa778985f"
            and digest(pin) == PINS["deps/package.tsv"], "Runtime or observer drift")
    require(source.APPROVED_PACKAGE == "435ddf764d239c7483f9506c5c4180b744c2ac05"
            and source.PACKAGE_TREE == "07dfa8a7082f39f56c309d9c1b645b699026ae79"
            and source.RUN_ID == 49288414518 and source.PACKAGE_VERSION == "1.7.1", "Canonical package")
    rows = json.loads(Path("validation/task04b/expected.json").read_bytes())
    require({k: len(v) for k, v in rows.items()} == dict(guard=1, inventory=6, shell=2,
            lifecycle=22, gateway=2, metadata=1, science=9, pressure=6), "Validation contract")


def main():
    require(__debug__, "Assertions required")
    parent, head, merge = event(json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes()), os.environ)
    candidate = binding(parent, head, merge)
    for rev in (head, merge):
        git("checkout", "--detach", "--quiet", rev)
        require(not git("status", "--porcelain", "--ignored"), "Dirty checkout")
        evidence(rev)
    if os.environ["GITHUB_JOB"] == JOBS[1]:
        subprocess.run([sys.executable, "-I", "-B", TESTS], check=True)
    require(not git("status", "--porcelain", "--ignored"), "Test pollution")
    print("PASS", os.environ["GITHUB_JOB"], "base", parent, "head", head,
          "test merge", merge, "tree", candidate)


if __name__ == "__main__":
    main()
