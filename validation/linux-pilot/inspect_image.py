from common import *
import ast,hashlib,tarfile,lzma
base="rocker/shiny@sha256:e1d27def9a616b1af71997f9e7fde05591328042ad10eebf118b460ffafe9a5b"
docker("pull","--platform","linux/amd64",base)
def metadata(image):return json.loads(out("image","inspect",image))[0]
b=metadata(base)
for variant in ("deployment",):
    tag="bsr03:"+variant
    image=metadata(tag)
    assert image["RootFS"]["Layers"][:len(b["RootFS"]["Layers"])]==b["RootFS"]["Layers"]
    cfg=image["Config"]
    assert cfg["User"]=="999" and cfg["Entrypoint"]==["/bin/bash","/opt/bsr/hosted/start.sh"] and cfg.get("Cmd") in (None,[]) and cfg.get("Healthcheck")
    assert cfg["Labels"]["org.breastsubtyper.package.revision"]=="b8a449c77100af9253da13927555454378832f32"
    assert not cfg.get("Volumes") and not any(re.search(r"(?i)(token|password|secret|credential)=",x) for x in cfg["Env"])
    assert "3839/tcp" not in cfg["ExposedPorts"]
    # Scan every non-base layer, including discarded files. Count apt-generated
    # package-manager logs separately and inspect their decoded contents below.
    archive=disk/"layers.tar"
    docker("save","-o",archive,tag)
    strict_files=[disk/"base.json",disk/"image.json"]
    for p,data in zip(strict_files,(b,image)):p.write_text(json.dumps([data]))
    strict=run(["python3",dep/"validation/release-layers.py",archive,*strict_files],ok=False)
    # Execute only the frozen member predicate. Count every refusal, including
    # multiple files hidden behind the original gate's first reported failure.
    predicate=next(n for n in ast.parse((dep/"validation/release-layers.py").read_text()).body if isinstance(n,ast.FunctionDef) and n.name=="check")
    context={"PurePosixPath":Path}
    exec(compile(ast.Module(body=[predicate],type_ignores=[]),"<frozen-predicate>","exec"),context)
    denied={};denied_elsewhere=0;pkg_layer=None
    bad=0;files=0;logs=0;logtypes=set();classes=set()
    secrets=re.compile(rb"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{30,}|SYNTHETIC_TASK03_CANARY")
    with tarfile.open(archive) as tar:
        manifest,=json.load(tar.extractfile("manifest.json"))
        assert len(manifest["Layers"])==len(image["RootFS"]["Layers"])
        layers=manifest["Layers"][len(b["RootFS"]["Layers"]):]
        conf=json.load(tar.extractfile(manifest["Config"]))
        steps=[x.get("created_by","") for x in conf["history"] if not x.get("empty_layer")][len(b["RootFS"]["Layers"]):]
        assert len(steps)==len(layers)
        pkg_layer=next(i for i,step in enumerate(steps) if "bash /opt/bsr/spec/install.sh" in step)
        for idx,layer in enumerate(layers):
            with tarfile.open(fileobj=tar.extractfile(layer),mode="r|*") as contents:
                for item in contents:
                    files+=1
                    p=Path(item.name); s=str(p)
                    try: context["check"](item)
                    except SystemExit:
                        if s in ("var/log/apt/history.log","var/log/apt/term.log","var/log/apt/eipp.log.xz","var/log/dpkg.log","var/log/alternatives.log") and idx<pkg_layer:
                            denied[s]=idx
                        else:
                            denied_elsewhere+=1
                    if p.is_absolute() or ".." in p.parts or ".git" in p.parts or p.name in ("package.tar","overlay.tar",".env","auth.json","counters.R","trace.tsv","mapping-input.rds") or p.suffix in (".bundle",".mbox",".key") or ("breastsubtyper" in s.lower() and s.endswith((".zip",".tar.gz"))):
                        bad+=1;classes.add("unexpected-path")
                    if not item.isfile() or not item.size:continue
                    if s.startswith("var/log/"):
                        logs+=1
                        if s in ("var/log/apt/history.log","var/log/apt/term.log","var/log/apt/eipp.log.xz","var/log/dpkg.log","var/log/alternatives.log"):logtypes.add(s)
                        else:bad+=1;classes.add("unreviewed-log")
                    f=contents.extractfile(item);overlap=b""
                    if s=="var/log/apt/eipp.log.xz":f=lzma.LZMAFile(f)
                    while chunk:=f.read(1048576):
                        if secrets.search(overlap+chunk):bad+=1;classes.add("content-marker");break
                        overlap=chunk[-160:]
    archive.unlink()
    history=out("history","--no-trunc","--format","{{.CreatedBy}}",tag)
    assert not re.search(r"ghp_[A-Za-z0-9]{30,}|BEGIN .*PRIVATE KEY|TASK03B_PKG|candidate.bundle",history)
    record(check="layer_scan",image=variant,base_layers=len(b["RootFS"]["Layers"]),nonbase=len(layers),entries=files,strict_gate=strict.returncode,os_logs=sorted(logtypes),flagged=bad,classes=sorted(classes),preinstall_os_log_layers=denied,other_strict_denials=denied_elsewhere,package_install_layer=pkg_layer)
    # A broader signature can also match an upstream library's public parser
    # fixture. Retain the gate outcome; do not print possible secret contents.
    if bad or strict.returncode: (disk/"layer-fail").touch()
    listing=out("run","--rm","--label",label,"--network=none",*limits,tag,"sh","-ec",
        'cd /opt/bsr/library/BreastSubtypeR && sha256sum --quiet -c /opt/bsr/spec/assets.sha256 && test -s DATA-PROVENANCE.md && test -s /opt/bsr/notices/COPYING && test -s /usr/share/doc/bsr-caddy/LICENSE && Rscript --vanilla /opt/bsr/spec/verify.R && caddy version && id -u')
    assert "Verified 91" in listing and "v2.11.9" in listing and listing.endswith("999")
    record(check="inventory",image=variant,packages=91,R="4.6.2",Bioconductor="3.24",caddy="2.11.9",uid=999)
    for filename in ("installed-r.tsv","os-packages.tsv"):
        data=docker("run","--rm","--label",label,"--network=none",tag,"cat","/opt/bsr/provenance/"+filename).stdout
        record(check="inventory_digest",file=filename,sha256=hashlib.sha256(data).hexdigest(),rows=len(data.splitlines())-1)
        if variant=="deployment":
            for line in data.decode().splitlines()[1:]:
                fields=line.split("\t")
                if len(fields)>=2 and all(re.fullmatch(r"[\w.+:~/-]+",v) for v in fields[:2]):
                    print("INVENTORY",filename,*fields[:2])
if (disk/"layer-fail").exists():raise SystemExit(1)
