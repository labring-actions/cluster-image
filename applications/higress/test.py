"""Offline Helm regression after downloading the upstream chart. Requires PyYAML."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import yaml

from uninstall import check


def run(*args, **env):
    return subprocess.check_output(args, text=True, env={**os.environ, **env})


def install(**env):
    return json.loads(run("bash", "install.sh", **env))


def render(args, fixtures=None, upgrade=False, error=None):
    flags = [x for x in args[2:] if x not in ("--reset-values", "--atomic")]
    if fixtures is not None:
        Path("fixtures.json").write_text(json.dumps({"fake": fixtures}))
        flags += ["-f", "fixtures.json"]
    if upgrade:
        flags += ["--is-upgrade"]
    result = subprocess.run([helm, "template", "--include-crds", *flags],
                            text=True, capture_output=True)
    if error:
        assert result.returncode and error in result.stderr, result.stderr
        return
    assert not result.returncode, result.stderr
    docs = [d for d in yaml.safe_load_all(result.stdout) if d]
    objects = {(d["kind"], d["metadata"].get("namespace", ""), d["metadata"]["name"]): d
               for d in docs}
    assert len(objects) == len(docs)
    return objects


helm = shutil.which("helm")
ns = "higress-external"
watch = "external-apps"
external = dict(PROFILE="external", NAME=ns, NAMESPACE=ns, INGRESS_CLASS="external",
                WATCH_NAMESPACE=watch, HTTPS_NODE_PORT="30443")
with tempfile.TemporaryDirectory() as tmp:
    shutil.copytree(Path(__file__).resolve().parent / "latest", tmp, dirs_exist_ok=True)
    os.chdir(tmp)
    os.environ.update(KUBECONFIG=tmp + "/absent", HELM_CONFIG_HOME=tmp, HELM_CACHE_HOME=tmp)
    for key in [*external, "HELM_OPTS"]:
        os.environ.pop(key, None)
    run("bash", "init.sh", "amd64", "higress", "v2.1.3")
    assert not Path("charts/higress-2.1.3.tgz").is_dir()
    # Capture the exact runtime argv. No live Helm command can run.
    Path("helm").write_text("#!/usr/bin/env python3\nimport json,sys\nprint(json.dumps(sys.argv[1:]))\n")
    Path("helm").chmod(0o755)
    os.environ["PATH"] = tmp + ":" + os.environ["PATH"]
    old = "upgrade --install higress -n higress-system charts/higress --create-namespace --render-subchart-notes".split()
    # A derived image forwards the default entry point to its trusted base.
    shutil.copy("install.sh", "higress-profile.sh")
    Path("install.sh").write_text('printf "%s" "$HELM_OPTS"\n')
    assert run("bash", "higress-profile.sh", "--base-install", HELM_OPTS="--set x=y") == "--set x=y"
    shutil.copy("higress-profile.sh", "install.sh")
    assert install() == old
    assert install(HELM_OPTS="--set global.local=true") == old + ["--set", "global.local=true"]
    default = render(old)
    # Compare to the original packaged umbrella, ignoring randomized console encryption keys.
    run(helm, "pull", "higress", "--repo", "https://higress.io/helm-charts", "--version", "2.1.3")
    original = render(["higress-2.1.3.tgz" if s == "charts/higress" else s for s in old])
    for manifests in (default, original):
        for (kind, _, _), obj in manifests.items():
            if kind == "Secret":
                obj.pop("data", None)
    assert default == original
    for key, value in [("GATEWAY_CPU_REQUEST", "0m"), ("GATEWAY_CPU_REQUEST", "10m,x=y"),
                       ("PROFILE", "typo"), ("PROFILE", ""), ("NAME", "higress"),
                       ("NAMESPACE", "higress-system"), ("WATCH_NAMESPACE", ns),
                       ("INGRESS_CLASS", "nginx"), ("WATCH_NAMESPACE", ""),
                       ("HTTPS_NODE_PORT", "80"), ("HTTPS_NODE_PORT", "32768"),
                       ("INGRESS_CLASS", "x,y"), ("HELM_OPTS", "--force")]:
        assert subprocess.run(["bash", "install.sh"], env={**os.environ, **external, key: value},
                              capture_output=True).returncode
    args = install(**external)
    assert json.loads(run("bash", "higress-profile.sh", "--base-install", **external)) == args
    assert args[:6] == ["upgrade", "--install", ns, "charts/external", "-n", ns]
    assert "--skip-crds" in args and "--atomic" in args
    # Replace only API reads in the temporary chart. Exercise the actual guard logic.
    render(args, error="WATCH_NAMESPACE")
    checks = Path("charts/external/templates/checks.yaml")
    text = checks.read_text()
    for query, replacement in [
        ('"v1" "Namespace" "" $watch', '.Values.fake.namespace'),
        ('"apiextensions.k8s.io/v1" "CustomResourceDefinition" "" $name', 'get $.Values.fake.crds $name | default dict'),
        ('(index $ref 0) (index $ref 1) (index $ref 2) (index $ref 3)', 'get $.Values.fake.objects (join "/" (rest $ref)) | default dict'),
        ('"v1" "Service" "" ""', '.Values.fake.services'),
    ]:
        text = text.replace("lookup " + query, replacement)
    assert "lookup " not in text
    checks.write_text(text)
    fake = dict(namespace=True, services=dict(items=[]), objects={},
                crds={name: d for (k, _, name), d in default.items() if k == "CustomResourceDefinition"})
    ext = render(args, fake)
    tuned = render(install(**external, GATEWAY_CPU_REQUEST="10m"), fake)
    assert tuned["DaemonSet", ns, "higress-gateway"]["spec"]["template"]["spec"]["containers"][0]["resources"]["requests"]["cpu"] == "10m"
    assert not ext.keys() & default.keys()
    assert len(ext) == 18 and len(fake["crds"]) == 4
    assert ("IngressClass", "", "external") in ext
    assert not ext["IngressClass", "", "external"]["metadata"].get("annotations")
    gw = ext["Service", ns, "higress-gateway"]["spec"]
    assert gw["externalTrafficPolicy"] == "Local" and gw["type"] == "NodePort"
    assert gw["ports"] == [dict(name="https", port=443, targetPort=443, nodePort=30443, protocol="TCP")]
    assert ext["Service", ns, "higress-controller"]["spec"]["type"] == "ClusterIP"
    pod = ext["DaemonSet", ns, "higress-gateway"]["spec"]["template"]
    assert not pod["spec"].get("hostNetwork") and "hostPort" not in str(pod)
    assert pod["spec"]["containers"][0]["resources"]["requests"] == dict(cpu="100m", memory="256Mi")
    ca = next(v for v in pod["spec"]["volumes"] if v["name"] == "higress-ca-root-cert")
    assert ca["secret"] == dict(secretName="istio-ca-secret",
                                items=[dict(key="ca-cert.pem", path="root-cert.pem")])
    assert ext["ServiceAccount", ns, "higress-gateway"]["automountServiceAccountToken"] is False
    assert ext["Role", ns, "higress-gateway-" + ns]["rules"] == [
        dict(apiGroups=[""], resources=["secrets"], verbs=["list"])]
    assert gw["selector"].items() <= pod["metadata"]["labels"].items()
    controller, pilot = ext["Deployment", ns, "higress-controller"]["spec"]["template"]["spec"]["containers"]
    assert {"--ingressClass=external", "--watchNamespace=" + watch,
            "--gatewaySelectorValue=" + ns + "-higress-gateway"} <= set(controller["args"])
    assert dict(name="ISTIO_WATCH_NAMESPACE", value=watch) in pilot["env"]
    for (kind, scope, name), d in ext.items():
        if kind == "ClusterRole":
            assert any(rule["resources"] == ["mutatingwebhookconfigurations"] and
                       set(rule["verbs"]) == {"list", "watch"} for rule in d["rules"])
            assert "secrets" not in str(d) and "*" not in str(d)
        if kind == "Role" and scope == watch:
            assert all(set(r["verbs"]) <= {"get", "list", "watch"} for r in d["rules"])
        if kind.endswith("RoleBinding"):
            assert d["subjects"][0]["namespace"] == ns
    render(args, dict(fake, crds={}), error="missing shared CRD")
    render(args, dict(fake, namespace=False), error="WATCH_NAMESPACE")
    fake["services"]["items"] = [dict(metadata=dict(name="other", namespace=watch),
                                       spec=dict(ports=[dict(nodePort=30443)]))]
    render(args, fake, error="NodePort conflict")
    fake["services"]["items"] = [ext["Service", ns, "higress-gateway"]]
    for key, obj in ext.items():
        ref = "/".join(key)
        render(args, dict(fake, objects={ref: obj}), error="refusing to adopt")
        obj["metadata"].update(labels={"app.kubernetes.io/managed-by": "Helm"},
                               annotations={"meta.helm.sh/release-name": ns,
                                            "meta.helm.sh/release-namespace": ns})
        fake["objects"][ref] = obj
    render(args, fake, upgrade=True)
    assert check(ext.values(), ns, ns, live=True) == set(ext)
    render(args, dict(fake, objects={}), upgrade=True, error="wrong release")
    fake["objects"]["IngressClass//external"]["metadata"]["annotations"] = {}
    render(args, fake, upgrade=True, error="refusing to adopt")
    try:
        check(ext.values(), ns, ns, live=True)
    except SystemExit as exc:
        assert "Ownership mismatch" in str(exc)
    else:
        raise AssertionError("unsafe uninstall")
    print(f"PASS default={len(default)} external={len(ext)} shared CRDs=4 collisions=0")
