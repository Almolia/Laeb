#!/usr/bin/env python3
"""Offline consistency check for the Kubernetes manifests.

`kubectl --dry-run=client` needs a live cluster to fetch the OpenAPI schema, so it
cannot validate anything on a laptop with no cluster. This checks the things that
actually break a deployment instead: selectors that match no pod labels, Services
pointing at ports no container exposes, env vars referencing Secret or ConfigMap keys
that do not exist, an HPA targeting a missing Deployment, and Ingress rules routing to
Services that were never defined.

    python3 scripts/validate_k8s.py
"""
from __future__ import annotations

import pathlib
import sys

try:
    import yaml
except ModuleNotFoundError:
    raise SystemExit("needs pyyaml:  make tools  (or pip install pyyaml)")

ROOT = pathlib.Path(__file__).resolve().parent.parent / "deploy" / "k8s"
PROBLEMS: list[str] = []
NOTES: list[str] = []


def load_all() -> list[dict]:
    docs = []
    for f in sorted(ROOT.rglob("*.yaml")):
        for d in yaml.safe_load_all(f.read_text()):
            if d:
                d["__file"] = str(f.relative_to(ROOT))
                docs.append(d)
    return docs


def main() -> int:
    docs = load_all()
    by_kind: dict[str, list[dict]] = {}
    for d in docs:
        by_kind.setdefault(d.get("kind", "?"), []).append(d)

    print(f"{len(docs)} resources across {len(set(d['__file'] for d in docs))} files\n")
    for k in sorted(by_kind):
        print(f"  {len(by_kind[k]):>3}  {k}")

    deployments = {d["metadata"]["name"]: d for d in by_kind.get("Deployment", [])}
    services = {d["metadata"]["name"]: d for d in by_kind.get("Service", [])}

    secret_keys: set[str] = set()
    for s in by_kind.get("Secret", []):
        secret_keys |= set((s.get("data") or {}) | (s.get("stringData") or {}))
    cm_keys: set[str] = set()
    for c in by_kind.get("ConfigMap", []):
        cm_keys |= set((c.get("data") or {}))

    # --- Deployments -----------------------------------------------------------
    for name, d in deployments.items():
        spec = d["spec"]
        sel = (spec.get("selector", {}).get("matchLabels") or {})
        labels = (spec.get("template", {}).get("metadata", {}).get("labels") or {})
        if not sel:
            PROBLEMS.append(f"Deployment/{name}: no selector.matchLabels")
        elif any(labels.get(k) != v for k, v in sel.items()):
            PROBLEMS.append(f"Deployment/{name}: selector {sel} does not match pod labels {labels}")

        for c in spec["template"]["spec"]["containers"]:
            for e in c.get("env", []) or []:
                vf = e.get("valueFrom") or {}
                skr = vf.get("secretKeyRef")
                if skr and skr.get("key") not in secret_keys:
                    PROBLEMS.append(
                        f"Deployment/{name}: env {e['name']} -> Secret key "
                        f"'{skr.get('key')}' does not exist")
                ckr = vf.get("configMapKeyRef")
                if ckr and ckr.get("key") not in cm_keys:
                    PROBLEMS.append(
                        f"Deployment/{name}: env {e['name']} -> ConfigMap key "
                        f"'{ckr.get('key')}' does not exist")
            if not c.get("resources", {}).get("requests"):
                NOTES.append(f"Deployment/{name}: container has no resource requests")
            is_worker = name.endswith("-worker")
            if not is_worker and not c.get("readinessProbe"):
                NOTES.append(f"Deployment/{name}: no readinessProbe")

    # --- Services --------------------------------------------------------------
    for name, s in services.items():
        sel = s["spec"].get("selector") or {}
        match = [n for n, d in deployments.items()
                 if (d["spec"]["template"]["metadata"].get("labels") or {}).items() >= sel.items()]
        if not match:
            PROBLEMS.append(f"Service/{name}: selector {sel} matches no Deployment")
        else:
            names = {p.get("name") for c in deployments[match[0]]["spec"]["template"]["spec"]["containers"]
                     for p in (c.get("ports") or [])}
            for port in s["spec"].get("ports", []):
                tp = port.get("targetPort")
                if isinstance(tp, str) and tp not in names:
                    PROBLEMS.append(
                        f"Service/{name}: targetPort '{tp}' is not a named port on "
                        f"{match[0]} (has {names or 'none'})")

    # --- HPA -------------------------------------------------------------------
    for h in by_kind.get("HorizontalPodAutoscaler", []):
        tgt = h["spec"]["scaleTargetRef"]["name"]
        if tgt not in deployments:
            PROBLEMS.append(f"HPA/{h['metadata']['name']}: targets missing Deployment '{tgt}'")
        else:
            for c in deployments[tgt]["spec"]["template"]["spec"]["containers"]:
                if not c.get("resources", {}).get("requests", {}).get("cpu"):
                    PROBLEMS.append(
                        f"HPA/{h['metadata']['name']}: target '{tgt}' has no CPU request, "
                        "so CPU-percentage autoscaling cannot work")

    # --- Ingress ---------------------------------------------------------------
    for ing in by_kind.get("Ingress", []):
        for rule in ing["spec"].get("rules", []):
            for path in rule.get("http", {}).get("paths", []):
                b = path["backend"]["service"]["name"]
                if b not in services:
                    PROBLEMS.append(f"Ingress: path {path['path']} -> missing Service '{b}'")

    # --- coverage --------------------------------------------------------------
    src = pathlib.Path(__file__).resolve().parent.parent / "services"
    code_services = {p.name for p in src.iterdir() if p.is_dir() and not p.name.startswith("_")}
    missing = sorted(code_services - set(deployments))
    if missing:
        PROBLEMS.append(f"services with no Deployment: {', '.join(missing)}")

    print(f"\n  {len(deployments)} Deployments, {len(services)} Services, "
          f"{len(secret_keys)} secret keys, {len(cm_keys)} config keys")

    if NOTES:
        print("\nnotes:")
        for n in NOTES:
            print("  -", n)
    if PROBLEMS:
        print(f"\n{len(PROBLEMS)} PROBLEM(S):")
        for p in PROBLEMS:
            print("  ✗", p)
        return 1
    print("\nAll manifests are internally consistent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
