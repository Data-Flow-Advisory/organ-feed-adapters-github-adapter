#!/usr/bin/env python3
"""Conformance check script for the Feed Adapters — GitHub Adapter organ."""
import json
import sys
import os
from pathlib import Path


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


def _load_json(path: Path) -> dict:
    with open(path) as f:
        return json.load(f)


def check_ports(repo_root: Path) -> bool:
    """Verify the connection-standard ports manifest (CONNECTORS.md).

    Asserts:
      1. ports.json parses and has the {inputs:[{name,type,required?}],
         outputs:[{name,type}]} shape.
      2. Every declared type exists in the (vendored) shared vocabulary
         (types.json).
      3. decide() actually READS each declared input name from ``state`` and
         WRITES each declared output name under ``output`` — sampled against
         the organ's own samples. Inputs use a mutation-witness check (removing
         the key changes the output); outputs are checked for presence.
    """
    from organ import run_organ

    ports_file = repo_root / "ports.json"
    if not ports_file.exists():
        print("ERROR: ports.json not found")
        return False
    try:
        ports = _load_json(ports_file)
    except Exception as e:  # noqa: BLE001
        print(f"ERROR: ports.json does not parse: {e}")
        return False
    print("✓ ports.json parses")

    if not isinstance(ports, dict) or "inputs" not in ports or "outputs" not in ports:
        print("ERROR: ports.json missing 'inputs'/'outputs'")
        return False
    inputs = ports["inputs"]
    outputs = ports["outputs"]
    if not isinstance(inputs, list) or not isinstance(outputs, list):
        print("ERROR: ports 'inputs'/'outputs' must be lists")
        return False
    for port in inputs:
        if not isinstance(port, dict) or "name" not in port or "type" not in port:
            print(f"ERROR: input port missing name/type: {port}")
            return False
    for port in outputs:
        if not isinstance(port, dict) or "name" not in port or "type" not in port:
            print(f"ERROR: output port missing name/type: {port}")
            return False
    print("✓ ports.json shape OK")

    # 2. Every type exists in the vendored vocabulary.
    types_file = repo_root / "types.json"
    if not types_file.exists():
        print("ERROR: vendored types.json not found")
        return False
    vocab = _load_json(types_file)
    vocab_types = vocab.get("types", vocab)
    for port in inputs + outputs:
        if port["type"] not in vocab_types:
            print(f"ERROR: type '{port['type']}' (port '{port['name']}') "
                  f"not in vocabulary")
            return False
    print("✓ all port types exist in vocabulary")

    # 3. decide reads/writes the declared names — sampled against samples.
    samples_dir = repo_root / "samples"
    samples = []
    if samples_dir.exists():
        for sf in sorted(samples_dir.glob("*.json")):
            try:
                samples.append((sf.name, _load_json(sf)))
            except Exception:  # noqa: BLE001
                pass

    # Output write-check: each declared output name must appear in output on
    # every run (and be produced across samples).
    for port in outputs:
        name = port["name"]
        seen = False
        for sname, data in samples:
            result = run_organ(data)
            if name in (result.get("output") or {}):
                seen = True
            else:
                print(f"ERROR: output '{name}' absent from output for {sname}")
                return False
        if not seen and samples:
            print(f"ERROR: output '{name}' never produced across samples")
            return False
        print(f"✓ decide writes declared output '{name}'")

    # Input read-check (mutation witness): for each input port, find a sample
    # where the key is present + non-empty, drop it, and confirm the output
    # changes — proving decide actually reads it.
    for port in inputs:
        name = port["name"]
        witnessed = False
        for sname, data in samples:
            state = (data.get("state") or {})
            if state.get(name):
                base = run_organ(data)
                mutated = json.loads(json.dumps(data))
                mutated["state"].pop(name, None)
                after = run_organ(mutated)
                if base.get("output") != after.get("output"):
                    witnessed = True
                    break
        if not witnessed:
            print(f"ERROR: input '{name}' not read by decide "
                  f"(no sample witnesses a behavioural dependency)")
            return False
        print(f"✓ decide reads declared input '{name}'")

    print("✓ ports manifest conformant")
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

    # Connection-standard ports manifest (CONNECTORS.md).
    if not check_ports(repo_root):
        print("ERROR: ports manifest conformance failed")
        sys.exit(1)

    print("\n✓ All conformance checks passed")


if __name__ == "__main__":
    main()
