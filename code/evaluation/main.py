#!/usr/bin/env python3
"""
Evaluation Runner for the Privacy Deletion Audit Agent.
Evaluates predictions against sample_deletion_requests.csv / sample_output.csv
(when a local dataset is supplied) plus self-contained synthetic edge cases,
measuring status accuracy, field-level accuracy, step-level P/R/F1, and exact
sequence match. Writes evaluation_report.md and usage_report.md.
"""

import argparse
import csv
import json
import os
import sys
import tempfile
import time

# Ensure UTF-8 output on Windows consoles
if sys.stdout.encoding != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from code.audit_engine import AuditEngine


def _build_synthetic_fixture(base_dir):
    """Create a tiny, fictional example.com fixture so tests run without private datasets."""
    os.makedirs(os.path.join(base_dir, "evidence", "records"), exist_ok=True)

    with open(os.path.join(base_dir, "user_identities.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["user_id", "name", "email", "phone", "email_hash", "updated_at"])
        w.writerow(["user_01", "Alex Example", "alex.current@example.com", "+1-555-0101", "a" * 64, "2026-08-01T00:00:00Z"])
        w.writerow(["user_02", "Jordan Sample", "jordan@example.com", "+1-555-0102", "b" * 64, "2026-08-01T00:00:00Z"])

    with open(os.path.join(base_dir, "user_audit_log.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["audit_id", "user_id", "field_name", "old_value", "new_value", "changed_at"])
        w.writerow(["audit_log_01", "user_01", "email", "alex.old@example.com", "alex.current@example.com", "2026-07-01T00:00:00Z"])

    with open(os.path.join(base_dir, "system_activity.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["activity_id", "event_time", "source_system", "target_system", "event_type", "resource_id", "reported_result", "details"])
        w.writerow(["act_01", "2026-08-05T00:00:00Z", "identity_linker", "account_service", "LINK_RESOURCE_IDENTITY", "account_1001", "SUCCESS", "Linked user_01"])
        w.writerow(["act_02", "2026-08-05T00:00:00Z", "identity_linker", "security_service", "LINK_RESOURCE_IDENTITY", "audit_record_1001", "SUCCESS", "Linked user_01"])
        w.writerow(["act_03", "2026-08-05T00:00:00Z", "identity_linker", "account_service", "LINK_RESOURCE_IDENTITY", "account_1002", "SUCCESS", "Linked user_02"])
        w.writerow(["act_04", "2026-08-05T00:00:00Z", "identity_linker", "security_service", "LINK_RESOURCE_IDENTITY", "audit_record_1002", "SUCCESS", "Linked user_02"])

    with open(os.path.join(base_dir, "evidence_files.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["file_id", "file_path", "origin", "captured_at"])
        w.writerow(["syn_ev_01", "evidence/records/snapshot_early.json", "service_exports", "2026-08-10T12:00:00Z"])
        w.writerow(["syn_ev_02", "evidence/records/snapshot_late.json", "service_exports", "2026-09-01T12:00:00Z"])

    early_payload = {
        "service_exports": {
            "account_service": {
                "profile_lookups": [
                    {"resource_id": "account_1001", "status_code": 404, "profile": None},
                    {"resource_id": "account_1002", "status_code": 404, "profile": None},
                ]
            },
            "integration_service": {
                "connectors": [
                    {
                        "resource_id": "data_flow_1001",
                        "customer_reference": "user_01",
                        "customer_email": "alex.old@example.com",
                        "enabled": True,
                    }
                ]
            },
            "backup_service": {
                "restore_entries": [
                    {
                        "resource_id": "backup_1001",
                        "customer_reference": "user_01",
                        "customer_email": "alex.old@example.com",
                        "restore_allowed": True,
                    }
                ]
            },
            "security_service": {
                "audit_records": [
                    {"resource_id": "audit_record_1001", "subject_reference": "user_01"},
                    {"resource_id": "audit_record_1002", "subject_reference": "user_02"},
                ]
            },
        }
    }
    late_payload = {
        "service_exports": {
            "integration_service": {
                "connectors": [
                    {
                        "resource_id": "data_flow_1001",
                        "customer_reference": "user_01",
                        "customer_email": "alex.old@example.com",
                        "enabled": False,
                    }
                ]
            },
            "backup_service": {
                "restore_entries": [
                    {
                        "resource_id": "backup_1001",
                        "customer_reference": "user_01",
                        "customer_email": "alex.old@example.com",
                        "restore_allowed": False,
                    }
                ]
            },
        }
    }

    with open(os.path.join(base_dir, "evidence", "records", "snapshot_early.json"), "w", encoding="utf-8") as f:
        json.dump(early_payload, f)
    with open(os.path.join(base_dir, "evidence", "records", "snapshot_late.json"), "w", encoding="utf-8") as f:
        json.dump(late_payload, f)


SYNTHETIC_INDEPENDENT_CASES = [
    {
        "case_id": "synthetic_custom_01",
        "email": "rectification.user@example.com",
        "requested_at": "2026-08-10T14:00:00Z",
        "reported_status": "NOT_STARTED",
        "reported_at": "",
        "audit_at": "2026-08-15T10:00:00Z",
        "request_text": (
            "Please update the mobile number on my profile and fix a typo in my name. "
            "Do NOT delete my profile or close the account."
        ),
        "description": "Non-deletion rectification request (GDPR Art. 16 style)",
        "expected_status": "NOT_APPLICABLE",
        "validation_fn": lambda pred: (
            pred["deletion_status"] == "NOT_APPLICABLE" and json.loads(pred["steps_json"]) == []
        ),
    },
    {
        "case_id": "synthetic_custom_02",
        "email": "alex.old@example.com",
        "requested_at": "2026-08-01T10:00:00Z",
        "reported_status": "COMPLETE",
        "reported_at": "2026-08-05T12:00:00Z",
        "audit_at": "2026-08-15T12:00:00Z",
        "request_text": "Please permanently delete my account and all personal data.",
        "description": "Historical email resolution with active data flow and restore risk at audit_at",
        "expected_status": "INCOMPLETE",
        "validation_fn": lambda pred: (
            pred["deletion_status"] == "INCOMPLETE"
            and any(s["operation"] == "REPORT_ACTIVE_DATA_FLOW" and s["phase"] == "FINDING" for s in json.loads(pred["steps_json"]))
            and any(s["operation"] == "REPORT_RESTORE_RISK" and s["phase"] == "FINDING" for s in json.loads(pred["steps_json"]))
            and any(s["operation"] == "DISABLE_DATA_FLOW" and s["phase"] == "REMEDIATION" for s in json.loads(pred["steps_json"]))
            and any(s["operation"] == "BLOCK_RESTORE" and s["phase"] == "REMEDIATION" for s in json.loads(pred["steps_json"]))
            and any(s["operation"] == "VERIFY_RECORD_PRESENT" and s["system_id"] == "security_service" for s in json.loads(pred["steps_json"]))
        ),
    },
    {
        "case_id": "synthetic_custom_03",
        "email": "alex.old@example.com",
        "requested_at": "2026-08-01T10:00:00Z",
        "reported_status": "COMPLETE",
        "reported_at": "2026-08-05T12:00:00Z",
        "audit_at": "2026-09-05T12:00:00Z",
        "request_text": "Please permanently delete my account and all personal data.",
        "description": "Temporal supersession: later evidence disables flow and blocks restore",
        "expected_status": "COMPLETE",
        "validation_fn": lambda pred: (
            pred["deletion_status"] == "COMPLETE"
            and any(s["operation"] == "VERIFY_DATA_FLOW_DISABLED" and s["evidence_id"] == "syn_ev_02" for s in json.loads(pred["steps_json"]))
            and any(s["operation"] == "VERIFY_RESTORE_BLOCKED" and s["evidence_id"] == "syn_ev_02" for s in json.loads(pred["steps_json"]))
            and any(s["operation"] == "VERIFY_RECORD_PRESENT" and s["system_id"] == "security_service" for s in json.loads(pred["steps_json"]))
        ),
    },
]


def evaluate_dataset(engine, sample_requests_path, sample_output_path):
    with open(sample_requests_path, encoding="utf-8") as f:
        samples = list(csv.DictReader(f))

    with open(sample_output_path, encoding="utf-8") as f:
        ground_truth = {r["case_id"]: r for r in csv.DictReader(f)}

    status_correct = 0
    exact_sequence_matches = 0
    total_samples = len(samples)

    total_gt_steps = 0
    total_pred_steps = 0
    step_exact_matches = 0
    step_set_matches = 0

    field_correct_counts = {
        "step_no": 0,
        "phase": 0,
        "operation": 0,
        "system_id": 0,
        "resource_id": 0,
        "state": 0,
        "evidence_id": 0,
    }
    field_total_eval = 0

    case_eval_details = []

    for s in samples:
        cid = s["case_id"]
        start_t = time.perf_counter()
        pred = engine.audit_request(s)
        dur_ms = (time.perf_counter() - start_t) * 1000

        gt = ground_truth[cid]
        p_status = pred["deletion_status"]
        g_status = gt["deletion_status"]

        status_ok = p_status == g_status
        if status_ok:
            status_correct += 1

        p_steps = json.loads(pred["steps_json"])
        g_steps = json.loads(gt["steps_json"])

        total_pred_steps += len(p_steps)
        total_gt_steps += len(g_steps)

        seq_match = p_steps == g_steps
        if seq_match:
            exact_sequence_matches += 1

        min_len = min(len(p_steps), len(g_steps))
        for i in range(min_len):
            ps = p_steps[i]
            gs = g_steps[i]
            field_total_eval += 1
            if ps == gs:
                step_exact_matches += 1
            for k in field_correct_counts:
                if ps.get(k) == gs.get(k):
                    field_correct_counts[k] += 1

        p_set = {
            (x["phase"], x["operation"], x["system_id"], x["resource_id"], x["state"], x["evidence_id"])
            for x in p_steps
        }
        g_set = {
            (x["phase"], x["operation"], x["system_id"], x["resource_id"], x["state"], x["evidence_id"])
            for x in g_steps
        }
        step_set_matches += len(p_set & g_set)

        case_eval_details.append({
            "case_id": cid,
            "status_pred": p_status,
            "status_gt": g_status,
            "status_ok": status_ok,
            "pred_steps_count": len(p_steps),
            "gt_steps_count": len(g_steps),
            "seq_match": seq_match,
            "duration_ms": dur_ms,
        })

    status_acc = status_correct / total_samples if total_samples else 0
    seq_acc = exact_sequence_matches / total_samples if total_samples else 0
    step_precision = step_exact_matches / total_pred_steps if total_pred_steps else 0
    step_recall = step_exact_matches / total_gt_steps if total_gt_steps else 0
    step_f1 = (
        2 * step_precision * step_recall / (step_precision + step_recall)
        if (step_precision + step_recall) > 0
        else 0
    )

    set_precision = step_set_matches / total_pred_steps if total_pred_steps else 0
    set_recall = step_set_matches / total_gt_steps if total_gt_steps else 0
    set_f1 = (
        2 * set_precision * set_recall / (set_precision + set_recall)
        if (set_precision + set_recall) > 0
        else 0
    )

    field_accuracies = {
        k: (field_correct_counts[k] / field_total_eval) if field_total_eval else 0
        for k in field_correct_counts
    }

    return {
        "total_samples": total_samples,
        "status_correct": status_correct,
        "status_acc": status_acc,
        "exact_sequence_matches": exact_sequence_matches,
        "seq_acc": seq_acc,
        "total_gt_steps": total_gt_steps,
        "total_pred_steps": total_pred_steps,
        "step_exact_matches": step_exact_matches,
        "step_precision": step_precision,
        "step_recall": step_recall,
        "step_f1": step_f1,
        "set_precision": set_precision,
        "set_recall": set_recall,
        "set_f1": set_f1,
        "field_accuracies": field_accuracies,
        "case_eval_details": case_eval_details,
    }


def evaluate_synthetic_cases():
    """Run the 3 self-contained synthetic independent cases."""
    results = []
    with tempfile.TemporaryDirectory() as tmpdir:
        _build_synthetic_fixture(tmpdir)
        engine = AuditEngine(tmpdir)
        for c in SYNTHETIC_INDEPENDENT_CASES:
            engine.reset_allocations()
            start_t = time.perf_counter()
            pred = engine.audit_request(c)
            dur_ms = (time.perf_counter() - start_t) * 1000
            passed = bool(c["validation_fn"](pred))
            results.append({
                "case_id": c["case_id"],
                "description": c["description"],
                "expected_status": c["expected_status"],
                "predicted_status": pred["deletion_status"],
                "passed": passed,
                "steps_json": pred["steps_json"],
                "duration_ms": dur_ms,
            })
    return results


def main():
    parser = argparse.ArgumentParser(description="Run evaluation against sample data and synthetic edge cases.")
    parser.add_argument(
        "--dataset_dir",
        default=os.path.join(REPO_ROOT, "dataset"),
        help="Path to dataset directory containing sample_deletion_requests.csv and sample_output.csv",
    )
    parser.add_argument(
        "--media_artifacts",
        default=None,
        help="Optional path to pre-extracted PNG/PDF media artifacts JSON file",
    )
    parser.add_argument(
        "--write_reports",
        action="store_true",
        help="Write generated Markdown metrics summary to code/evaluation/ (off by default to avoid overwriting curated reports).",
    )
    args = parser.parse_args()

    dataset_dir = os.path.abspath(args.dataset_dir)
    sample_requests_path = os.path.join(dataset_dir, "sample_deletion_requests.csv")
    sample_output_path = os.path.join(dataset_dir, "sample_output.csv")

    print("Evaluating 3 self-contained synthetic independent test cases...")
    synthetic_results = evaluate_synthetic_cases()
    syn_passed = sum(1 for r in synthetic_results if r["passed"])
    for r in synthetic_results:
        status_label = "PASSED" if r["passed"] else "FAILED"
        print(f"  [{status_label}] {r['case_id']}: {r['description']} ({r['duration_ms']:.2f} ms)")

    eval_metrics = None
    if os.path.exists(sample_requests_path) and os.path.exists(sample_output_path):
        print(f"\nEvaluating on sample dataset: {dataset_dir}")
        engine = AuditEngine(dataset_dir, media_artifacts_path=args.media_artifacts)
        eval_metrics = evaluate_dataset(engine, sample_requests_path, sample_output_path)

        print("\n================== EVALUATION SUMMARY ==================")
        print(f"Case-Level Deletion Status Accuracy: {eval_metrics['status_correct']}/{eval_metrics['total_samples']} ({eval_metrics['status_acc']*100:.1f}%)")
        print(f"Exact Step Sequence Accuracy:        {eval_metrics['exact_sequence_matches']}/{eval_metrics['total_samples']} ({eval_metrics['seq_acc']*100:.1f}%)")
        print(f"Step-Level Positional F1:            {eval_metrics['step_f1']*100:.1f}% (P={eval_metrics['step_precision']*100:.1f}%, R={eval_metrics['step_recall']*100:.1f}%)")
        print(f"Step-Level Set F1:                   {eval_metrics['set_f1']*100:.1f}% (P={eval_metrics['set_precision']*100:.1f}%, R={eval_metrics['set_recall']*100:.1f}%)")
        print(f"Synthetic Independent Cases Passed:  {syn_passed}/{len(synthetic_results)}")
        print("========================================================\n")
    else:
        print(
            f"\nNote: No sample dataset found at {dataset_dir}; skipped sample dataset evaluation.\n"
            f"Synthetic Independent Cases Passed: {syn_passed}/{len(synthetic_results)}\n"
        )

    if args.write_reports and eval_metrics is not None:
        out_path = os.path.join(os.path.dirname(__file__), "latest_eval_summary.md")
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(
                f"# Latest Evaluation Run Summary\n\n"
                f"- Case-Level Deletion Status Accuracy: **{eval_metrics['status_correct']}/{eval_metrics['total_samples']} ({eval_metrics['status_acc']*100:.1f}%)**\n"
                f"- Exact Step Sequence Accuracy: **{eval_metrics['exact_sequence_matches']}/{eval_metrics['total_samples']} ({eval_metrics['seq_acc']*100:.1f}%)**\n"
                f"- Step-Level Positional F1: **{eval_metrics['step_f1']*100:.1f}%** (Precision: {eval_metrics['step_precision']*100:.1f}%, Recall: {eval_metrics['step_recall']*100:.1f}%)\n"
                f"- Step-Level Set F1: **{eval_metrics['set_f1']*100:.1f}%** (Precision: {eval_metrics['set_precision']*100:.1f}%, Recall: {eval_metrics['set_recall']*100:.1f}%)\n"
                f"- Synthetic Independent Cases Passed: **{syn_passed}/{len(synthetic_results)}**\n"
            )
        print(f"Wrote evaluation summary to {out_path}")

    if syn_passed != len(synthetic_results):
        sys.exit(1)


if __name__ == "__main__":
    main()
