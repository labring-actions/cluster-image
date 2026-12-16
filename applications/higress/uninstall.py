"""Check ownership of every v2.1.3 external object before Helm uninstall."""
import argparse
import json
import subprocess

import yaml


def check(objects, name, namespace, live=False):
    refs = set()
    identity = False
    for obj in objects:
        meta = obj["metadata"]
        kind = obj["kind"]
        ref = (kind, meta.get("namespace", ""), meta["name"])
        if ref in refs or kind in ("Namespace", "CustomResourceDefinition"):
            raise SystemExit(f"Unexpected object {ref}")
        refs.add(ref)
        if ref == ("ConfigMap", namespace, "higress-external-identity"):
            identity = True
        if live:
            annotations = meta.get("annotations", {})
            if (annotations.get("meta.helm.sh/release-name") != name or
                    annotations.get("meta.helm.sh/release-namespace") != namespace or
                    meta.get("labels", {}).get("app.kubernetes.io/managed-by") != "Helm"):
                raise SystemExit(f"Ownership mismatch for {ref}")
    if not identity or len(refs) != 18:
        raise SystemExit("Expected a complete v2.1.3 external release")
    return refs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("namespace")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if args.name == "higress" or args.namespace == "higress-system":
        parser.error("reserved default instance")
    release = [args.name, "-n", args.namespace]
    manifest = subprocess.check_output(["helm", "get", "manifest", *release])
    expected = check(filter(None, yaml.safe_load_all(manifest)), args.name, args.namespace)
    current = json.loads(subprocess.check_output(
        ["kubectl", "get", "-f", "-", "-o", "json"], input=manifest))
    if check(current["items"], args.name, args.namespace, live=True) != expected:
        raise SystemExit("Live objects differ from release")
    if args.execute:
        subprocess.run(["helm", "uninstall", *release, "--wait", "--no-hooks"], check=True)
    else:
        print("Ownership verified. No resources deleted.")
