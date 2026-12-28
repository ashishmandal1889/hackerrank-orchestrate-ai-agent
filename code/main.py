#!/usr/bin/env python3
"""
Main entry point for the Privacy Deletion Audit Agent.
Audits privacy deletion requests against local system evidence and writes
ordered compliance findings, remediation plans, and verification steps.
"""

import argparse
import csv
import os
import sys

# Ensure UTF-8 output on Windows consoles
if sys.stdout.encoding != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

# Ensure project root is importable so `from code.audit_engine import ...` works
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from code.audit_engine import AuditEngine


def parse_args():
    parser = argparse.ArgumentParser(description="Audit privacy deletion requests.")
    parser.add_argument(
        "--dataset_dir",
        default=os.path.join(REPO_ROOT, "dataset"),
        help="Path to dataset directory containing evidence and metadata (default: ./dataset)",
    )
    parser.add_argument(
        "--input_file",
        default=None,
        help="Path to deletion requests CSV file (defaults to <dataset_dir>/deletion_requests.csv)",
    )
    parser.add_argument(
        "--output_file",
        default=os.path.join(REPO_ROOT, "output.csv"),
        help="Path to write output CSV file (defaults to ./output.csv)",
    )
    parser.add_argument(
        "--media_artifacts",
        default=None,
        help=(
            "Optional path to JSON file containing pre-extracted PNG/PDF evidence entries "
            "(defaults to MEDIA_ARTIFACTS_PATH env var or <dataset_dir>/media_artifacts.json)."
        ),
    )
    return parser.parse_args()


def case_sort_key(case_id):
    try:
        return (0, int(case_id.split("_")[1]), case_id)
    except (IndexError, ValueError):
        return (1, 0, case_id)


def main():
    args = parse_args()
    dataset_dir = os.path.abspath(args.dataset_dir)
    input_file = (
        os.path.abspath(args.input_file)
        if args.input_file
        else os.path.join(dataset_dir, "deletion_requests.csv")
    )
    output_file = os.path.abspath(args.output_file)

    if not os.path.exists(dataset_dir):
        sys.exit(
            f"Error: Dataset directory not found: {dataset_dir}\n"
            "Place the HackerRank Orchestrate dataset under ./dataset or pass --dataset_dir."
        )
    if not os.path.exists(input_file):
        sys.exit(f"Error: Input file not found: {input_file}")

    print(f"Initializing Audit Engine with dataset: {dataset_dir}")
    engine = AuditEngine(dataset_dir, media_artifacts_path=args.media_artifacts)

    print(f"Reading deletion requests from: {input_file}")
    with open(input_file, encoding="utf-8") as f:
        requests = list(csv.DictReader(f))

    print(f"Auditing {len(requests)} deletion requests...")
    engine.reset_allocations()
    results = [engine.audit_request(req) for req in requests]

    # Sort results deterministically by case_id numerical order
    results.sort(key=lambda r: case_sort_key(r["case_id"]))

    os.makedirs(os.path.dirname(output_file) or ".", exist_ok=True)
    print(f"Writing audit results to: {output_file}")
    fieldnames = ["case_id", "deletion_status", "steps_json"]
    with open(output_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(results)

    print(f"Successfully generated {len(results)} rows in {output_file}.")


if __name__ == "__main__":
    main()
