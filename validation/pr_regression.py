"""Portable decision, provenance and contract tests using synthetic records only."""
import hashlib, importlib.util, json, os, re, subprocess, sys, tempfile
from pathlib import Path
from unittest.mock import patch
from copy import deepcopy

if not __debug__:
    raise SystemExit("Run without -O")
sys.dont_write_bytecode = True
os.environ.update(PYTHONDONTWRITEBYTECODE="1", GIT_ALLOW_PROTOCOL="file")
r = Path.cwd()
def deny_network(event, args):
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise AssertionError("Offline test attempted network access")


sys.addaudithook(deny_network)
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Do not let a simulated approval inherit a real GitHub job file.
for key in list(os.environ):
    if key.startswith("GITHUB_"):
        del os.environ[key]
def git(*args):
    return subprocess.check_output(["git","--no-optional-locks","--no-replace-objects",*args])
def gt(*args):
    return git(*args).decode().strip()
def sha(data):
    return hashlib.sha256(data).hexdigest()
base = gt("rev-parse","HEAD")
tree = gt("rev-parse","HEAD^{tree}")
sys.path.insert(0,str(r/"validation"))
import release_source as s
spec = importlib.util.spec_from_file_location("ctl", r/"validation/release-control.py")
ctl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ctl)
checks = []
def ok(label, value):
    assert value, label
    checks.append(["accept",label])
def rejects(label, fn):
    try:
        fn()
    except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as err:
        checks.append(["reject",label])
        return
    raise AssertionError("Unexpected acceptance: "+label)

def verify():
    return s.verify_distribution(r,base)
runtime,pin = verify()
ok("Exact checked commit, files, index and 15 runtime inputs",
   len(runtime.rstrip(b"\0").split(b"\0")) == 15 and sha(runtime) == s.RUNTIME_HASH and pin == (r/s.PIN).read_bytes())
rejects("Tree instead of commit",lambda:s.verify_distribution(r,tree))
rejects("Stale deployment",lambda:s.verify_distribution(r,gt("rev-parse","HEAD^")))
rejects("Symbolic deployment",lambda:s.verify_distribution(r,"HEAD"))
original_git = s.git
for kind in ["100755 blob","120000 blob","160000 commit","missing","wrong index"]:
    def altered(root,*args):
        if args[-1] == s.APPROVAL:
            if args[0]=="ls-tree" and kind!="wrong index":
                data=original_git(root,*args)
                return b"" if kind=="missing" else data.replace(b"100644 blob",kind.encode())
            if args[0]=="ls-files" and kind=="wrong index": return b""
        return original_git(root,*args)
    with patch.object(s,"git",altered):
        rejects("Git entry "+kind,verify)
with patch.object(Path,"is_symlink",lambda self:self.name=="hosted"):
    rejects("Redirected directory",verify)
with patch.object(Path,"is_file",lambda self:self.name!="distribution-approval.json"):
    rejects("Missing regular worktree file",verify)
read = Path.read_bytes
with patch.object(Path,"read_bytes",lambda self:read(self)+(b" " if self.name=="distribution-approval.json" else b"")):
    rejects("Unstaged approval substitution",verify)
marker,doc = [(r/name).read_bytes() for name in (s.MARKER,s.APPROVAL)]
def check_bytes(label,m=marker,d=doc):
    with patch.object(s,"committed_file",side_effect=[m,d]) as files:
        rejects(label,verify)
bad=doc.replace(b'"approved"',b'"declined"')
check_bytes("Changed document",d=bad)
check_bytes("Simultaneous marker and document replacement",marker.replace(sha(doc).encode(),sha(bad).encode()),bad)
check_bytes("Path traversal",marker.replace(s.APPROVAL.encode(),b"../elsewhere"))
check_bytes("Same document, different path",marker.replace(b"hosted/",b"other/"))
check_bytes("Wrong declared digest",marker.replace(sha(doc).encode(),b"f"*64))
check_bytes("Malformed marker",b"{")
check_bytes("Malformed document",d=b"null")
check_bytes("Missing document bytes",d=b"")
check_bytes("Different whitespace",d=doc+b"\n")
check_bytes("Duplicate marker key",marker.replace(b"{",b'{"distribution_review_record":null,'))
# Exercise semantic checks independently, simulating a parser returning inconsistent fields.
unpack=json.loads
def change(obj,path,value):
    for k in path[:-1]: obj=obj[k]
    obj[path[-1]]=value
for path,bad in [
    (["decision"],"pending"),(["release"],"1.7.0"),(["custody","status"],"pending"),
    (["maintainer"],"other"),(["package","version"],"1.7.0"),(["package","commit"],"f"*40),
    (["package","tree"],"0"*40),(["package","validation_run"],0),(["package","validation_check"],0),
    (["deployment","parent"],"1"*40),(["deployment","reviewed_tree"],tree),
    (["deployment","runtime_inputs_sha256"],"1"*64),(["deployment","observer_inputs_sha256"],"a"*64),
    (["deployment","dependency_lock_sha256"],"2"*64),(["companion_archives"],[]),
    (["companion_archives",0,"name"],"wrong"),(["companion_archives",1,"bytes"],0),
    (["companion_archives",2,"sha256"],"3"*64)]:
    record=unpack(doc)
    change(record,path,bad)
    with patch.object(s.json,"loads",lambda b:record if b==doc else unpack(b)), \
         patch.object(s,"committed_file",lambda root,commit,n:(root/n).read_bytes()):
        rejects("Inconsistent "+".".join(map(str,path)),verify)

pkg=s.APPROVED_PACKAGE
def context(run):
    return dict(DEP_SHA=base,PACKAGE_SHA=pkg,GITHUB_RUN_ID=run,GITHUB_RUN_ATTEMPT="1",
        GITHUB_WORKFLOW_REF=ctl.REPOSITORY+"/.github/workflows/publish.yml@refs/heads/main",
        GITHUB_WORKFLOW_SHA=base,GITHUB_SHA=base,GITHUB_REPOSITORY=ctl.REPOSITORY,
        GITHUB_REF="refs/heads/main",GITHUB_REF_PROTECTED="true",GITHUB_EVENT_NAME="workflow_dispatch",
        GITHUB_ACTOR="sifakise",GITHUB_ACTOR_ID="29406706",GITHUB_TRIGGERING_ACTOR="sifakise",
        APPROVED_DEPLOYMENT=base,PUBLIC_REPO="true",GITHUB_REPOSITORY_ID="1473700865",
        RELEASE_APPROVERS="sifakise",ARTIFACT_ID="777",RECEIPT_SHA="b"*64,ROOT_DIGEST="sha256:"+"a"*64)

def state(run="201",publish=False):
    env=context(run)
    name="ghcr-release" if publish else "ghcr-build"
    actor=dict(type="User",login="sifakise",id=29406706)
    bound=dict(id=142 if publish else 141,name=name)
    protection=dict(**bound,can_admins_bypass=False,
        deployment_branch_policy=dict(protected_branches=False,custom_branch_policies=True),
        protection_rules=[dict(type="required_reviewers",prevent_self_review=False,
            reviewers=[dict(type="User",reviewer=deepcopy(actor))])])
    branches=dict(total_count=1,branch_policies=[dict(type="branch",name="main")])
    phrase=ctl.phrase(run,env["RECEIPT_SHA"],env["ROOT_DIGEST"]) if publish else f"BUILD {run} {base} {pkg}"
    history=[dict(state="approved",user=actor,environments=[bound],comment=phrase)]
    if publish:history+=state(run)["history"]
    detail=dict(id=int(run),run_attempt=1,event="workflow_dispatch",head_sha=base,head_branch="main",
        repository=dict(id=1473700865),path=".github/workflows/publish.yml",
        actor=deepcopy(actor),triggering_actor=deepcopy(actor))
    return dict(env=env,protection=protection,branches=branches,history=history,publish=publish,detail=detail)

def decision(x,real=False,write=False):
    run=x["env"]["GITHUB_RUN_ID"]
    api={"actions/runs/"+run+"/approvals":x["history"],"actions/runs/"+run:x["detail"]}
    for state_item in ([state(run),x] if x["publish"] else [x]):
        path="environments/"+("ghcr-release" if state_item["publish"] else "ghcr-build")
        api[path]=state_item["protection"]
        api[path+"/deployment-branch-policies"]=state_item["branches"]
    with patch.object(os,"environ",dict(os.environ,**x["env"])), patch.object(ctl,"read_review_api",side_effect=api.__getitem__), \
         patch.object(ctl,"verify_distribution",s.verify_distribution if real else lambda *_:None):
        if write:
            ctl.record_approval(not x["publish"])
            return
        audit=ctl.check_approval(not x["publish"])
        return (audit["dispatcher_id"]==29406706 and audit["build"]["user_id"]==29406706 and
                ("publication" in audit)==x["publish"] and audit["run"]==run)
ok("Run 201 BUILD with real Git verification and simulated GitHub",decision(state(),True))
again=state("202")
again["history"]=state()["history"]
rejects("Fresh dispatch 202 reusing 201",lambda:decision(again))
ok("Fresh 202 with separate BUILD",decision(state("202")))
ok("Separate same-maintainer PUBLISH after BUILD",decision(state(publish=True),True))
for publish in (False,True):
    original=state(publish=publish)
    prefix="PUBLISH " if publish else "BUILD "
    current=original["history"][0]
    for path,bad in [
        (["env","GITHUB_RUN_ATTEMPT"],"2"),(["env","GITHUB_RUN_ID"],"222"),(["env","GITHUB_REF"],"refs/tags/main"),
        (["env","GITHUB_EVENT_NAME"],"push"),(["env","GITHUB_REF_PROTECTED"],"false"),
        (["env","GITHUB_WORKFLOW_REF"],"other"),(["env","GITHUB_WORKFLOW_SHA"],"0"*40),
        (["env","DEP_SHA"],"0"*40),(["env","PACKAGE_SHA"],"2"*40),(["env","PUBLIC_REPO"],"false"),
        (["env","APPROVED_DEPLOYMENT"],"8"*40),(["env","GITHUB_ACTOR_ID"],"1"),
        (["env","GITHUB_ACTOR"],"unauthorized"),
        (["env","GITHUB_TRIGGERING_ACTOR"],"unauthorized"),
        (["env","GITHUB_REPOSITORY_ID"],"2"),(["detail","actor","login"],"unauthorized"),
        (["detail","actor","id"],1),(["detail","triggering_actor","type"],"Bot"),
        (["detail","triggering_actor","id"],1),(["detail","head_branch"],"wrong"),
        (["detail","head_sha"],"f"*40),(["detail","id"],100),(["detail","run_attempt"],2),
        (["detail","path"],".github/workflows/build-test.yml"),(["detail","repository","id"],12),
        (["protection","protection_rules",0,"reviewers",0,"reviewer","id"],123),
        (["protection","protection_rules",0,"reviewers",0,"reviewer","login"],"unauthorized"),
        (["protection","protection_rules",0,"reviewers"],[{},{}]),
        (["protection","can_admins_bypass"],True),(["protection","protection_rules"],[]),
        (["protection","protection_rules",0,"prevent_self_review"],True),
        (["protection","protection_rules",0,"reviewers"],[]),
        (["protection","protection_rules",0,"reviewers",0,"type"],"Team"),
        (["protection","deployment_branch_policy"],None),(["branches","total_count"],2),
        (["branches","branch_policies",0,"name"],"*"),(["branches","branch_policies",0,"type"],"tag"),
        (["history"],[]),(["history",0,"comment"],""),(["history",0,"state"],"rejected"),
        (["history",0,"user","type"],"Bot"),(["history",0,"user","login"],"unauthorized"),
        (["history",0,"user","id"],99),(["history",0,"environments",0,"id"],13),
        (["history",0,"environments",0,"name"],"other")]:
        x=deepcopy(original)
        change(x,path,bad)
        rejects(prefix+".".join(map(str,path)),lambda:decision(x))
    for label,row in [("duplicate",current),("conflict",dict(current,state="rejected"))]:
        x=deepcopy(original)
        x["history"].append(row)
        rejects(prefix+label,lambda:decision(x))
    x=deepcopy(original)
    del x["protection"]["can_admins_bypass"]
    rejects(prefix+"unobservable admin protection",lambda:decision(x))
    x=deepcopy(original)
    x["history"][0]["environments"].append(dict(name="other",id=15))
    rejects(prefix+"mixed targets",lambda:decision(x))
    x=deepcopy(original)
    x["history"]=state(publish=not publish)["history"]
    rejects(prefix+"other gate only or unexpected extra review",lambda:decision(x))
for label,value in [("wrong deployment",base),("wrong package",pkg)]:
    x=state()
    x["history"][0]["comment"]=x["history"][0]["comment"].replace(value,"f"*40)
    rejects("BUILD comment "+label,lambda:decision(x))
for label,path,value in [("wrong allowlist",["env","RELEASE_APPROVERS"],"unauthorized"),
        ("empty allowlist",["env","RELEASE_APPROVERS"],""),
        ("expanded allowlist",["env","RELEASE_APPROVERS"],"sifakise,unauthorized"),
        ("wrong earlier reviewer",["history",1,"user","id"],123),
        ("shared environment",["history",1,"environments",0,"id"],142),
        ("no build history",["history"],state(publish=True)["history"][:1]),
        ("stale build history",["history",1,"comment"],"BUILD 1"),
        ("build phrase as publication",["history",0,"comment"],state()["history"][0]["comment"]),
        ("receipt",["env","RECEIPT_SHA"],"c"*64),("root",["env","ROOT_DIGEST"],"sha256:"+"d"*64),
        ("invalid artifact",["env","ARTIFACT_ID"],"0")]:
    x=state(publish=True)
    change(x,path,value)
    rejects("PUBLISH "+label,lambda:decision(x))
with tempfile.TemporaryDirectory() as tmp:
    folder=Path(tmp)
    x=state()
    x["env"].update(GITHUB_OUTPUT=str(folder/"output"))
    decision(x,write=True)
    build=json.loads((folder/"output").read_text().split("=",1)[1])
    ctl.check_build_record(build,x["env"])
    def prebuild(value):
        return subprocess.run([sys.executable,'-B',r/'validation/release-control.py','verify-build'],
            env=dict(os.environ,**x['env'],BUILD_AUTHORIZATION=value),capture_output=True,check=True)
    ok('Pre-build CLI accepts only matching job output',prebuild(json.dumps(build)).returncode==0)
    rejects('Missing build job output',lambda:prebuild(''))
    rejects('Stale build job output',lambda:prebuild(json.dumps(dict(build,run="199"))))
    ok("Verified BUILD evidence in job output",build["build"]["environment"]=="ghcr-build" and "publication" not in build)
    for k,bad in [("run","202"),("attempt",2),("deployment","0"*40),("package","0"*40),("dispatcher_id",7)]:
        rejects("Build audit "+k,lambda:ctl.check_build_record(dict(build,**{k:bad}),x["env"]))
    x=state(publish=True)
    x["env"].update(DISK=tmp)
    decision(x,write=True)
    pub=json.loads((folder/"approvals.json").read_bytes())
    ok("Both decisions retained, publication binds exact artifact, receipt and root",
       pub["build"]==build["build"] and pub["artifact_id"]=="777"
       and pub["receipt_sha256"]==x["env"]["RECEIPT_SHA"] and pub["root_digest"]==x["env"]["ROOT_DIGEST"]
       and pub["publication"]["user_id"]==29406706 and pub["publication"]["comment"]==x["history"][0]["comment"])
    rejects("Refuse to overwrite decision file",lambda:decision(x,write=True))
assert len(checks) == 168

# Recreate contract-shaped inputs. These are never scientific observations.
import suite
import contextlib
import io
import pr_gate as gate

ids = []


def case(key, fn, negative=True):
    assert key not in ids, key
    if negative:
        rejects(key, fn)
    else:
        fn()
        ok(key, True)
    ids.append(key)


def altered_copy(doc, keys, value):
    copy = deepcopy(doc)
    change(copy, keys, value)
    return copy


def synthetic():
    source = dict(deployment=base, deployment_tree=tree, distribution_sha256=s.APPROVAL_SHA,
                  reviewed_runtime=s.REVIEWED_RUNTIME, reviewed_runtime_tree=s.REVIEWED_TREE,
                  reviewed_package=s.REVIEWED_PACKAGE, runtime_hash=s.RUNTIME_HASH,
                  reviewed_observer_hash=s.OBSERVER_HASH, run="201", **s.package_receipt(),
                  tag=f"v{s.PACKAGE_VERSION}-{pkg[:12]}-{base}-r201")
    image = dict(config_digest="sha256:"+"1"*64, platform_digest="sha256:"+"2"*64,
                 root_digest="sha256:"+"3"*64, archive_sha256=sha(b"synthetic"))
    rows = json.loads((r/"validation/task04b/expected.json").read_bytes())
    for group in rows.values():
        for row in group:
            name = row["check"]
            if name.startswith("user-and-system-bits-"):
                row["group_writables"] = {"0": 1}
            if name == "scratch-trip":
                row.update(baseline=[0, 0], writer_status=1, partial_bytes=67108865,
                           partial_entries=4097, detection_from_command_start_s=1, stop_from_command_start_s=2)
            row.update({
                "image-identity": dict(deployment=base, id=image["config_digest"], bytes=1),
                "service-listeners": dict(listeners=["0100007F:0EFF", "00000000:0EFE"]),
                "chart-contract": dict(cpu="200000 100000", memory="4000000000"),
                "kernel-mounts": dict(root_options=["rw"], supplementary_groups=[1000]),
                "websocket-refused-declaration": dict(after_entries=0, before_entries=0),
                "legitimate-scratch": dict(baseline=[0, 0], end=[0, 0], peak=[2, 1]),
                "retired-download": dict(status="410"),
                "normal-term": dict(seconds=1), "child-recovery": dict(seconds=1),
                "exit-observed": dict(lifecycle="Hosted gateway ready."),
            }.get(name, {}))
    return source, image, rows


source, image, rows = synthetic()


def verify_rows(value):
    assert suite.verify(value, image, source) is True


def row_index(group, name):
    return next(i for i, row in enumerate(rows[group]) if row["check"] == name)


verify_rows(rows)
number = 9
for group in suite.STAGES:
    subset = deepcopy(rows)
    del subset[group]
    case("R"+str(number), lambda: verify_rows(subset))
    number += 1
    for pos in range(len(rows[group])):
        bad_rows = altered_copy(rows, [group, pos], {})
        case("R"+str(number), lambda: verify_rows(bad_rows))
        number += 1
assert number == 66
for key, group, name, field, value in [
    ("R66", "metadata", "websocket-refused-declaration", "status", "accepted"),
    ("R69", "science", "retired-download", "status", "200"),
    ("R70", "lifecycle", "normal-term", "seconds", 30),
    ("R71", "lifecycle", "chart-contract", "cpu", "100000 100000"),
    ("R72", "pressure", "scratch-trip", "partial_bytes", 0),
    ("F18", "inventory", "layers-runtime-assets-lock", "lock_sha256", "019b1e426f0a059e067564c9cec53eb9080244bb71b2cf045eac59345a667808"),
]:
    data = altered_copy(rows, [group, row_index(group, name), field], value)
    case(key, lambda: verify_rows(data))
case("R67", lambda: verify_rows(dict(rows, science=rows["science"]*2)))
case("R68", lambda: verify_rows(dict(rows, science=[row for row in rows["science"]
                                                    if row["check"] != "direct-PAM50"])))
for key, label in [("R153", "R"), ("R154", "OS")]:
    pos = next(i for i, item in enumerate(rows["inventory"]) if item.get("source") == label)
    case(key, lambda: verify_rows(altered_copy(rows, ["inventory", pos, "sha256"], "0"*64)))


def store(folder, filename, data):
    (folder/filename).write_text(json.dumps(data), encoding="utf8")


# Stub every observer before calling suite.main. No image, tool or subprocess is launched.
with tempfile.TemporaryDirectory() as td, contextlib.redirect_stdout(io.StringIO()):
    work = Path(td)
    store(work, "identity.json", image)
    store(work, "source.json", source)

    def simulate(stage=None, mode=None):
        queue = iter(suite.STAGES)

        def observer(*args, **kwargs):
            current = next(queue)
            body = ("PASS synthetic no-follow and bounded resource pressure checks" if current == "guard"
                    else "\n".join("EVIDENCE "+json.dumps(row) for row in rows[current]))
            if stage == current and mode == 1:
                raise subprocess.TimeoutExpired("synthetic", 1)
            if stage == current and mode == 2:
                body = ""
            return subprocess.CompletedProcess([], int(stage == current and mode == 0), body)

        with patch.object(suite.subprocess, "run", observer), patch.object(os, "environ", dict(os.environ, DISK=td)):
            suite.main()

    for i, stage in enumerate(suite.STAGES):
        for mode in range(3):
            case("R"+str(156+i*3+mode), lambda: simulate(stage, mode))
            assert not (work/"evidence.json").exists()
    case("R180", simulate, False)
    assert json.loads((work/"evidence.json").read_bytes()) == rows
    case("R181", simulate)
    (work/"handoff").mkdir()
    (work/"release.oci.tar").write_bytes(b"synthetic")
    env = dict(context("201"), GITHUB_OUTPUT=str(work/"outputs"), GITHUB_STEP_SUMMARY=str(work/"summary"),
               DISK=td, BUILD_AUTHORIZATION=json.dumps(build), ROOT_DIGEST=image["root_digest"])
    with patch.object(os, "environ", dict(os.environ, **env)):
        ctl.seal(work)
        receipt = work/"handoff/receipt.json"
        sealed = receipt.read_bytes()
        doc = json.loads(sealed)
        env["RECEIPT_SHA"] = os.environ["RECEIPT_SHA"] = sha(sealed)
        approved = state(publish=True)
        approved["env"].update(env)
        approved["history"][0]["comment"] = ctl.phrase("201", env["RECEIPT_SHA"], env["ROOT_DIGEST"])
        decision(approved, write=True)
        case("R76", lambda: ctl.transfer(work), False)
        for i, name in enumerate(s.package_receipt()):
            case("R"+str(144+i), lambda: ctl.check_receipt(altered_copy(doc, ["source", name], "wrong"), env))
        for key, name, value in [("R86", "GITHUB_RUN_ATTEMPT", "2"), ("R87", "GITHUB_RUN_ID", "202"),
                                 ("R88", "PACKAGE_SHA", "7"*40)]:
            case(key, lambda: ctl.check_receipt(doc, dict(env, **{name:value})))
        for key, name in [("R184", "distribution_sha256"), ("R186", "deployment_tree"),
                          ("F20", "runtime_hash"), ("F21", "package"), ("F22", "production_run"),
                          ("F23", "reviewed_observer_hash")]:
            case(key, lambda: ctl.check_receipt(altered_copy(doc, ["source", name], "wrong"), env))
        missing = deepcopy(doc)
        del missing["source"]["distribution_sha256"]
        case("R185", lambda: ctl.check_receipt(missing, env))
        for key, name, value in [("F25", "lock_sha256", "0"*64), ("F26", "locked", 90)]:
            where = ["stages", "inventory", row_index("inventory", "layers-runtime-assets-lock"), name]
            case(key, lambda: ctl.check_receipt(altered_copy(doc, where, value), env))
        missing = deepcopy(doc)
        del missing["stages"]["inventory"][row_index("inventory", "layers-runtime-assets-lock")]["lock_sha256"]
        case("F27", lambda: ctl.check_receipt(missing, env))
        audit = json.loads((work/"approvals.json").read_bytes())
        for i, name in enumerate(["receipt_sha256", "artifact_id", "root_digest", "publication.login",
                                  "publication.user_id", "publication.comment", "build.user_id"]):
            store(work, "approvals.json", altered_copy(audit, name.split("."), "wrong"))
            case("R"+str(187+i), lambda: ctl.transfer(work))
        store(work, "approvals.json", audit)
        receipt.write_bytes(sealed+b" ")
        case("R84", lambda: ctl.transfer(work))
        receipt.write_bytes(sealed)
        (work/"release.oci.tar").write_bytes(b"synthetic\0")
        case("R85", lambda: ctl.transfer(work))

# Approval parser and transport boundaries, including pagination and redirects.
x = state(publish=True)
def approve(history, reviewer="sifakise"):
    return ctl.approval(history, "201", "b"*64, "sha256:"+"a"*64, reviewer)


case("R77", lambda: approve(x["history"]), False)
case("R78", lambda: approve([]))
case("R81", lambda: approve(x["history"], "someone"))
for key, where, value in [
    ("R79", [0,"comment"], "ok"), ("R80", [0,"environments",0,"name"], "other"),
    ("R82", [0,"comment"], ctl.phrase("201","d"*64,"sha256:"+"a"*64)),
    ("R83", [0,"state"], "rejected"),
]:
    case(key, lambda: approve(altered_copy(x["history"], where, value)))
case("R89", lambda: ctl.absent(404, {"errors":[{"code":"MANIFEST_UNKNOWN"}]}), False)
for i, status in enumerate([200,401,403,404,404,503]):
    case("R"+str(90+i), lambda: ctl.absent(status, {"errors":[{"code":"DENIED"}]} if i==4 else {}))


def transport(status, link):
    response = io.BytesIO(b"[]")
    response.status = status
    response.headers = {"Link":"next"} if link else {}
    with patch("urllib.request.OpenerDirector.open", return_value=response), \
            patch.object(os, "environ", dict(os.environ, READ_APPROVAL_TOKEN="fixture")):
        assert ctl.read_review_api("actions/runs/201/approvals") == []


for i, status in enumerate([200,200,403,404,302]):
    case("I"+str(i+4), lambda: transport(status, i==1), i!=0)

common = dict(head_sha=pkg, status="completed", conclusion="success", name="Package validation")
production = [
    dict(common, repository=dict(id=795883616, full_name=s.PACKAGE_REPO), id=s.RUN_ID,
         event="push", head_branch="devel", workflow_id=429143443, path=s.WORKFLOW,
         run_attempt=1, head_commit=dict(id=pkg, tree_id=s.PACKAGE_TREE), check_suite_id=133238276086),
    dict(common, run_id=s.RUN_ID, id=s.CHECK_ID, head_branch="devel", run_attempt=1,
         check_run_url=f"{s.API}/check-runs/{s.CHECK_ID}"),
    dict(common, id=s.CHECK_ID, check_suite=dict(id=133238276086), app=dict(id=15368)),
]
case("R117", lambda: s.verify_production(*production), False)
changes = [[i] if not field else [i,field] for i in range(3)
           for field in ("","status","conclusion","head_sha","id")]
changes += [[0,k] for k in ("event","head_branch","run_attempt","workflow_id","path","repository","head_commit")]
changes += [[2,"app"],[2,"check_suite"],[1,"run_id"],[1,"check_run_url"]]
for i, where in enumerate(changes):
    case("R"+str(118+i), lambda: s.verify_production(*altered_copy(production, where, {})))
for i, revision in enumerate([gate.BASE, s.REVIEWED_PACKAGE, "3"*40]):
    case("R"+str(106+i), lambda: s.verify_source(r, revision))
for i, value in enumerate([s.PACKAGE_VERSION, s.ARCHIVE_HASH]):
    case("R"+str(109+i), lambda: s.verify_pin(pin.replace(value.encode(), b"wrong"), pkg))
for i, replies in enumerate([[b"moved"],[pkg.encode(),b"other"],[pkg.encode(),s.PACKAGE_TREE.encode(),b"bad"]]):
    with patch.object(s, "git", side_effect=replies):
        case("R"+str(111+i), lambda: s.verify_source(r, pkg))

lock = (r/"deps/sources.tsv").read_bytes()
assert len(lock.splitlines()) == 91 and sha(lock) == gate.PINS["deps/sources.tsv"]
for i, name in enumerate(["BiocGenerics","Biobase","S4Vectors","SparseArray"]):
    changed = lock.replace(("/Archive/"+name+"/").encode(), b"/")
    case("F"+str(8+i), lambda: gate.require(sha(changed)==gate.PINS["deps/sources.tsv"], "URL drift"))
for name in gate.PINS:
    raw = (r/name).read_bytes()
    assert sha(raw) == gate.PINS[name] and sha(raw+b" ") != gate.PINS[name]


# Inert metadata fixture. The layer is a string, never a filesystem or executable.
import tarfile
oci_spec = importlib.util.spec_from_file_location("oci", r/"validation/verify-oci.py")
oci = importlib.util.module_from_spec(oci_spec)
oci_spec.loader.exec_module(oci)


def archive_test(which):
    objects = {"oci-layout": b'{"imageLayoutVersion":"1.0.0"}'}

    def blob(kind, obj):
        raw = json.dumps(obj, sort_keys=True).encode()
        key = sha(raw)
        objects["blobs/sha256/"+key] = raw
        return dict(mediaType=kind, digest="sha256:"+key, size=len(raw))

    layer = blob("application/vnd.oci.image.layer.v1.tar+gzip", "fixture")
    labels = {"org.opencontainers.image.revision": base, "org.opencontainers.image.base.digest": oci.BASE,
              "org.breastsubtyper.package.revision": "wrong" if which == 3 else pkg,
              "org.breastsubtyper.package.tree": s.PACKAGE_TREE, "org.opencontainers.image.version": "1.7.1"}
    config = blob(oci.CONFIG, dict(os="linux", architecture="amd64", config=dict(Labels=labels),
                                  rootfs=dict(type="layers", diff_ids=[layer["digest"]])))
    platform = blob(oci.MANIFEST, dict(schemaVersion=2, mediaType=oci.MANIFEST, config=config, layers=[layer]))
    platform["platform"] = dict(os="linux", architecture="amd64")
    subject = "0"*64 if which == 6 else platform["digest"][7:]
    statement = blob("application/vnd.in-toto+json", dict(predicateType="https://slsa.dev/provenance/v1",
                                                           subject=[dict(digest=dict(sha256=subject))]))
    att = blob(oci.MANIFEST, dict(config=config, layers=[statement]))
    att["annotations"] = {"vnd.docker.reference.type":"attestation-manifest",
                          "vnd.docker.reference.digest":platform["digest"]}
    index = dict(schemaVersion=2, mediaType=oci.INDEX, manifests=[platform,att]+[platform]*(which==7))
    objects["index.json"] = json.dumps(index).encode()
    root = oci.digest_bytes(objects["index.json"])
    if which == 4:
        objects["blobs/sha256/"+layer["digest"][7:]] = b'"changed"'
    if which == 5:
        objects["index.json"] = json.dumps(dict(schemaVersion=2, manifests=[platform])).encode()
    with tempfile.TemporaryDirectory() as td:
        path = Path(td)/"test.tar"
        with tarfile.open(path, "w") as tar:
            for name, value in objects.items():
                member = tarfile.TarInfo(name)
                member.size = len(value)
                tar.addfile(member, io.BytesIO(value))
        result = oci.inspect_archive(path, root, root if which == 2 else config["digest"], source)
        assert len(set(result.values())) == 4


for i in range(1,8):
    case("R"+str(i), lambda: archive_test(i), i!=1)

# Any drift in the inactive release workflow must fail, including these focused mutations.
proposal = "proposals/publish.yml"
original = (r/proposal).read_bytes()
for i, (needle, replacement) in enumerate([
    ("  validate:\n", "  validate:\n    permissions: {packages: write}\n"),
    ("python3 validation/task04b/suite.py", "true"),
    ("python3 validation/task04b/suite.py", "false && python3 validation/task04b/suite.py"),
    ("Require this run's explicit human publication decision", "skip\n        if: false"),
    ("bash validation/publish.sh publish", "docker build ."),
    ("validated-oci-", "unverified-"), ("workflow_dispatch:", "push:"),
    ("environment: ghcr-release", ""), ("checkout@de0fac2e4500dabe0009e67214ff5f5447ce83dd","checkout@main"),
    ("/handoff/release.oci.age", "/handoff/release.oci.tar"),
    ("vars.GHCR_APPROVED_DEPLOYMENT_SHA", "github.sha"),
    ("BUILD_AUTHORIZATION:", "UNBOUND:"), ("python3 validation/release-control.py verify-build", "true"),
    ("steps.review.outputs.authorization", "github.sha"), ("publication decision", "publication decision\n        if: false"),
    ("environment: ghcr-build", "environment: ghcr-release"),
    ("  build_review:\n", "  build_review:\n    permissions: {packages: write}\n"),
    ("id: review", "id: review\n        continue-on-error: true"), ("authorize-build", "verify-build"),
    ("id: review", "id: review\n        env: {AGE_IDENTITY: exposed}"),
    ("github.actor_id == '29406706'", "true"), ("needs: build_review", ""),
    ("needs: build_review", "needs: build_review\n    if: always()"),
    ("needs: build_review", "needs: build_review\n    environment: ghcr-release"),
    ("  validate:\n", "  validate:\n    permissions: {actions: write}\n"),
    ("needs: validate", "needs: build_review"), ("environment: ghcr-release", "environment: ghcr-build"),
    ("release-control.py authorize\n", "release-control.py verify-build\n"),
], 1):
    changed = original.replace(needle.encode(), replacement.encode(), 1)
    assert changed != original
    case("W"+str(i), lambda: gate.require(sha(changed)==gate.PINS[proposal], "Template changed"))

# No remote reads or package checkout. The real SHA-256 comparison of an archive
# remains a separate custody test. These cases isolate downstream failure paths.
for i, desc in enumerate([b"Version: 0\n", b"Version: 1.7.1\n"]):
    with patch.object(s,"git",side_effect=[pkg.encode(),s.PACKAGE_TREE.encode(),b"listing",desc,b"bad"]), \
            patch.object(s,"PACKAGE_HASH",sha(b"listing")):
        case("R"+str(114+i), lambda: s.verify_source(r, pkg))
with patch.object(s, "verify_source", return_value=None), patch.object(s, "git", return_value=b"bad"), \
        tempfile.TemporaryDirectory() as td:
    case("R116", lambda: s.prepare_package(r, Path(td)/"missing", pin, pkg))
case("R155", lambda: ctl.require_unused("old-tag"))
with patch.object(s, "committed_file", return_value=b'{}'):
    case("R183", verify)

old = git("show", gate.BASE+":deps/sources.tsv")
assert sha(old) == "019b1e426f0a059e067564c9cec53eb9080244bb71b2cf045eac59345a667808"
pairs = list(zip(old.splitlines()[1:], lock.splitlines()[1:], strict=True))
assert len(pairs) == 90
changed_urls = []
for previous, current in pairs:
    left, right = previous.split(b"\t"), current.split(b"\t")
    assert left[:2]+left[3:] == right[:2]+right[3:]
    if left[2] != right[2]:
        changed_urls.append(left[0].decode())
        assert right[2].replace(b"/Archive/"+left[0]+b"/", b"/") == left[2]
assert set(changed_urls) == {"BiocGenerics","Biobase","S4Vectors","SparseArray"}
case("F7", lambda: s.runtime_index(r, gate.BASE))
case("F14", lambda: s.verify_pin(pin, "0"*40))
case("F24", lambda: ctl.check_receipt(altered_copy(doc,
    ["stages", "inventory", row_index("inventory","layers-runtime-assets-lock"), "lock_sha256"], sha(old)), env))
assert not (r/".github/workflows/publish.yml").exists()
assert len(s.OBSERVER_FILES) == 14 and len(s.RUNTIME_FILES) == 15
assert s.verify_distribution(r, base)[1] == pin

# The only checkout is of already authenticated objects. Simulate the external
# responses, keeping the local clean-tree check and materialization real.
def source_case(invalid):
    routes = dict(zip([f"/actions/runs/{s.RUN_ID}",f"/actions/jobs/{s.CHECK_ID}",
                       f"/check-runs/{s.CHECK_ID}"], production))
    def remote(repo, *args):
        if args[0] == "ls-remote":
            assert args[1:] == ("--exit-code",s.DEPLOYMENT,"refs/heads/main")
            return (base+"\trefs/heads/main\n").encode()
        return original_git(repo, *args)

    with tempfile.TemporaryDirectory() as td, contextlib.ExitStack() as stack:
        folder = Path(td)
        stack.enter_context(patch.object(os, "environ", dict(os.environ, DEP_SHA=base, GITHUB_SHA=base,
                                       GITHUB_RUN_ID="201", PACKAGE_SHA=pkg)))
        stack.enter_context(patch.object(s, "git", remote))
        reads = stack.enter_context(patch.object(s, "read_api", side_effect=routes.__getitem__))
        clone = stack.enter_context(patch.object(s, "clone_devel"))
        package = stack.enter_context(patch.object(s, "prepare_package"))
        if invalid:
            stack.enter_context(patch.object(s, "APPROVAL_SHA", "0"*64))
            case("I3", lambda: s.prepare(r, folder))
            assert not (reads.called or clone.called or package.called or list(folder.iterdir()))
            return
        s.prepare(r, folder)
        assert reads.call_count == 3 and clone.call_count == package.call_count == 1
        assert json.loads((folder/"source.json").read_bytes()) == source
        material = folder/"image-input"
        assert {f.relative_to(material).as_posix() for f in material.rglob("*") if f.is_file()} == set(s.RUNTIME_FILES) | {s.PIN}
        assert all((material/n).read_bytes() == (r/n).read_bytes() for n in (*s.RUNTIME_FILES, s.PIN))


source_case(True)
source_case(False)
print(json.dumps(dict(policy=168, additional=ids, count=len(checks))))
