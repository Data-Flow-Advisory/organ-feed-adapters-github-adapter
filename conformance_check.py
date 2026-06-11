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

    print("\n✓ All conformance checks passed")


if __name__ == "__main__":
    main()
