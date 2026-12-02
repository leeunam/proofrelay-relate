"""Fixture execution and classification of rows returned by Relate."""

import json
from collections import defaultdict
from hashlib import sha256


CHECKS = {
    "checkout-route-test": ("routing.yaml", lambda content: content.decode().strip() in ("route: primary", "route: canary")),
    "webhook-route-test": ("routing.yaml", lambda content: content.decode().strip() == "route: primary"),
    "pricing-tier-test": ("catalog.json", lambda content: json.loads(content)["tiers"] == ["free", "pro"]),
}


def names(values):
    return all(isinstance(value, str) and value.strip() for value in values)


def validate_manifest(manifest):
    if not isinstance(manifest, dict):
        raise ValueError("Invalid fixture manifest: expected an object.")
    artifacts, components, claims = (manifest.get(key) for key in ("artifacts", "components", "claims"))
    if not isinstance(artifacts, list) or not names(artifacts) or len(artifacts) != len(set(artifacts)):
        raise ValueError("Invalid fixture manifest: artifacts must be unique names.")
    if not isinstance(components, dict) or not names(components) or set(artifacts).intersection(components):
        raise ValueError("Invalid fixture manifest: components must have names distinct from artifacts.")
    if any(not isinstance(children, list) or not names(children) for children in components.values()):
        raise ValueError("Invalid fixture manifest: component dependencies must be lists of names.")
    if not isinstance(claims, dict) or not claims or not names(claims):
        raise ValueError("Invalid fixture manifest: expected named claims.")
    for claim, spec in claims.items():
        if not isinstance(spec, dict) or not names(spec.get(key) for key in ("check", "component")):
            raise ValueError(f"Invalid fixture manifest: claim {claim!r} needs a check and component name.")


def parse_manifest(manifest_data):
    try:
        manifest = json.loads(manifest_data)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"Invalid fixture manifest: {error}") from error
    validate_manifest(manifest)
    return manifest


def load_fixture(path):
    manifest_data = (path / "manifest.json").read_bytes()
    manifest = parse_manifest(manifest_data)
    manifest_id = sha256(manifest_data).hexdigest()
    snapshots = {
        name: {artifact: (path / name / artifact).read_bytes() for artifact in manifest["artifacts"]}
        for name in ("baseline", "target")
    }
    return manifest, manifest_id, snapshots


def run_suite(files, selected=None):
    """Execute the selected acceptance predicates against the chosen snapshot."""
    check_ids = CHECKS if selected is None else selected
    results = {}
    for check in check_ids:
        artifact, predicate = CHECKS[check]
        try:
            passed = predicate(files[artifact])
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"Invalid input {artifact!r} for check {check!r}: {error}") from error
        results[check] = "pass" if passed else "fail"
    return results


def classify(target, rows):
    grouped = defaultdict(list)
    for row in rows:
        grouped[(row["claim"], row["check"])].append(row)

    reports = []
    for (claim, check), dependencies in sorted(grouped.items()):
        first = dependencies[0]
        diagnostics = first.get("diagnostics", [])
        connected = sorted(
            (row for row in dependencies if row.get("artifact") is not None),
            key=lambda row: (row["artifact"], row["path"]),
        )
        observed = connected and all(row["verified_digest"] and row["target_digest"] for row in connected)
        paths = [
            {key: row[key] for key in ("artifact", "path", "relationship_types", "verified_digest", "target_digest")}
            for row in connected
        ]
        changed = [path for path in paths if path["verified_digest"] != path["target_digest"]]
        if diagnostics or not first["run"] or first["run_manifest"] != first["target_manifest"] or not observed:
            status = "unknown"
        elif first["verified_snapshot"] == target:
            status = "passed_on_target" if first["result"] == "pass" else "failed_on_target"
        elif changed:
            status = "stale"
        elif first["result"] == "pass":
            status = "reusable"
        else:
            status = "unknown"
        report = {
            "claim": claim,
            "check": check,
            "run": first["run"],
            "verified_snapshot": first["verified_snapshot"],
            "status": status,
            "paths": paths,
        }
        if diagnostics:
            report["diagnostics"] = diagnostics
        reports.append(report)

    return {
        "target": target,
        "checks_to_rerun": sorted({item["check"] for item in reports if item["status"] == "stale"}),
        "claims": reports,
    }
