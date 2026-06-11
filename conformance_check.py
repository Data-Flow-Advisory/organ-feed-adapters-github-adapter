#!/usr/bin/env python3
"""Conformance check script for the Feed Adapters — GitHub Adapter organ.

Two layers of conformance:

1. CONTRACT (CONTRACT.md) — ``decide`` returns ``{output, rationale,
   self_metric}`` with a ``confidence`` self-metric, on empty state and on
   every sample.

2. PORTS (CONNECTORS.md — the connection standard) — the organ declares a
   typed ``ports.json`` and it is honest:
     a. ``ports.json`` parses into ``{"inputs": [...], "outputs": [...]}`` with
        every entry carrying a ``name`` and a vocabulary ``type``.
     b. Every referenced ``type`` exists in the shared vocabulary
        (``types.json``, vendored beside this script — the orchestrator repo is
        private, so a network fetch in CI is not available).
     c. ``decide`` actually READS each declared input name (from ``state``) and
        WRITES each declared output name (under ``output``), sampled against the
        organ's own samples.
"""
import json
import re
import sys
import os
from pathlib import Path


# Patterns proving the organ reads a key off ``state`` — state.get("name") or
# state["name"] (with optional whitespace, either quote style).
def _reads_state_key(source: str, name: str) -> bool:
    pat = r"state\s*(?:\.get\(|\[)\s*[\"']" + re.escape(name) + r"[\"']"
    return re.search(pat, source) is not None


def check_ports(repo_root: Path) -> bool:
    """Verify the ports manifest parses, types exist, and decide reads/writes
    the declared names (sampled against the organ's own samples)."""
    ports_file = repo_root / "ports.json"
    if not ports_file.exists():
        print("ERROR: ports.json not found")
        return False
    try:
        ports = json.loads(ports_file.read_text())
    except (ValueError, OSError) as e:
        print(f"ERROR: ports.json does not parse: {e}")
        return False
    print("✓ ports.json parses")

    inputs = ports.get("inputs")
    outputs = ports.get("outputs")
    if not isinstance(inputs, list) or not isinstance(outputs, list):
        print("ERROR: ports.json must have list 'inputs' and 'outputs'")
        return False
    for kind, ports_list in (("input", inputs), ("output", outputs)):
        for p in ports_list:
            if not isinstance(p, dict) or "name" not in p or "type" not in p:
                print(f"ERROR: each {kind} port needs 'name' and 'type': {p!r}")
                return False

    # (b) every referenced type exists in the shared vocabulary.
    vocab_file = repo_root / "types.json"
    if not vocab_file.exists():
        print("ERROR: types.json (vocabulary) not found")
        return False
    try:
        vocab = json.loads(vocab_file.read_text()).get("types", {})
    except (ValueError, OSError) as e:
        print(f"ERROR: types.json does not parse: {e}")
        return False
    for p in inputs + outputs:
        if p["type"] not in vocab:
            print(f"ERROR: type '{p['type']}' (port '{p['name']}') "
                  f"not in the vocabulary (types.json)")
            return False
    print(f"✓ all {len(inputs) + len(outputs)} port type(s) exist in the vocabulary")

    # (c) decide reads each declared input name and writes each declared output
    #     name — sampled against the organ's own samples.
    source = (repo_root / "organ.py").read_text()
    samples = []
    samples_dir = repo_root / "samples"
    if samples_dir.exists():
        for sf in sorted(samples_dir.glob("*.json")):
            samples.append(json.loads(sf.read_text()))

    from organ import run_organ

    for port in inputs:
        name = port["name"]
        if not _reads_state_key(source, name):
            print(f"ERROR: decide does not read declared input '{name}' off state")
            return False
        # The declared input must be a real wiring address: it appears in the
        # state of at least one sample.
        if samples and not any(name in (s.get("state") or {}) for s in samples):
            print(f"ERROR: declared input '{name}' never appears in any sample state")
            return False
    print(f"✓ decide reads all {len(inputs)} declared input name(s)")

    for s in samples or [{"state": {}}]:
        out = run_organ(s).get("output", {})
        for port in outputs:
            if port["name"] not in out:
                print(f"ERROR: decide does not write declared output "
                      f"'{port['name']}' under output")
                return False
    print(f"✓ decide writes all {len(outputs)} declared output name(s)")

    return True


def check_contract(result: dict) -> bool:
    """Verify result matches CONTRACT.md shape."""
    required_top = {"output", "rationale", "self_metric"}
    if not isinstance(result, dict):
        print("ERROR: result is not a dict")
        return False

    if not all(k in result for k in required_top):
        missing = required_top - set(result.keys())
        print(f"ERROR: missing keys {missing}")
        return False

    if not isinstance(result["self_metric"], dict):
        print("ERROR: self_metric is not a dict")
        return False

    if "confidence" not in result["self_metric"]:
        print("ERROR: self_metric missing 'confidence'")
        return False

    return True


def main():
    """Run conformance checks."""
    repo_root = Path(__file__).parent

    # Check organ.py exists
    organ_file = repo_root / "organ.py"
    if not organ_file.exists():
        print("ERROR: organ.py not found")
        sys.exit(1)
    print("✓ organ.py exists")

    # Test with empty state
    from organ import run_organ

    result = run_organ({"state": {}})
    if not check_contract(result):
        print("ERROR: empty state contract violation")
        sys.exit(1)
    print("✓ contract OK: empty state")

    # Test each sample
    samples_dir = repo_root / "samples"
    if samples_dir.exists():
        for sample_file in sorted(samples_dir.glob("*.json")):
            with open(sample_file) as f:
                input_data = json.load(f)

            result = run_organ(input_data)
            if not check_contract(result):
                print(f"ERROR: {sample_file.name} contract violation")
                sys.exit(1)
            print(f"✓ contract OK: {sample_file.name}")
    else:
        print("WARNING: no samples directory")

    # Ports conformance (CONNECTORS.md)
    if not check_ports(repo_root):
        print("ERROR: ports conformance failed")
        sys.exit(1)
    print("✓ ports conformance OK")

    print("\n✓ All conformance checks passed")


if __name__ == "__main__":
    main()
