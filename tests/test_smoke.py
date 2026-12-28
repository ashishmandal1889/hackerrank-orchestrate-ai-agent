"""
Self-contained smoke tests using only fictional example.com data.
Verifies the full pipeline (CLI + AuditEngine + Evaluation) without
requiring the private HackerRank Orchestrate dataset.
"""

import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from code.audit_engine import AuditEngine
from code.evaluation.main import _build_synthetic_fixture, evaluate_synthetic_cases


class TestDeletionAuditSmoke(unittest.TestCase):
    def test_synthetic_independent_cases(self):
        results = evaluate_synthetic_cases()
        self.assertEqual(len(results), 3)
        for r in results:
            self.assertTrue(r["passed"], f"Synthetic case failed: {r['case_id']}")

    def test_cli_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            _build_synthetic_fixture(tmpdir)
            req_path = os.path.join(tmpdir, "deletion_requests.csv")
            out_path = os.path.join(tmpdir, "out.csv")
            with open(req_path, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["case_id", "email", "requested_at", "reported_status", "reported_at", "audit_at", "request_text"])
                w.writerow(["case_1", "alex.old@example.com", "2026-08-01T10:00:00Z", "COMPLETE", "2026-08-05T12:00:00Z", "2026-08-15T12:00:00Z", "Delete my account."])
                w.writerow(["case_2", "alex.old@example.com", "2026-08-01T10:00:00Z", "COMPLETE", "2026-08-05T12:00:00Z", "2026-09-05T12:00:00Z", "Delete my account."])
                w.writerow(["case_3", "jordan@example.com", "2026-08-01T10:00:00Z", "NOT_STARTED", "", "2026-08-15T12:00:00Z", "Please stop the promotional emails and leave the account active."])

            proc = subprocess.run(
                [sys.executable, os.path.join(REPO_ROOT, "code", "main.py"), "--dataset_dir", tmpdir, "--output_file", out_path],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"CLI failed:\n{proc.stdout}\n{proc.stderr}")

            with open(out_path, encoding="utf-8") as f:
                rows = list(csv.DictReader(f))

            self.assertEqual([r["case_id"] for r in rows], ["case_1", "case_2", "case_3"])
            self.assertEqual([r["deletion_status"] for r in rows], ["INCOMPLETE", "COMPLETE", "NOT_APPLICABLE"])
            self.assertEqual(json.loads(rows[2]["steps_json"]), [])

            # Check consecutive 1-based step numbering and phase order
            phase_rank = {"FINDING": 1, "REMEDIATION": 2, "VERIFICATION": 3}
            for r in rows[:2]:
                steps = json.loads(r["steps_json"])
                self.assertEqual([s["step_no"] for s in steps], list(range(1, len(steps) + 1)))
                ranks = [phase_rank[s["phase"]] for s in steps]
                self.assertEqual(ranks, sorted(ranks))

    def test_optional_media_artifacts_loader(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            _build_synthetic_fixture(tmpdir)
            os.makedirs(os.path.join(tmpdir, "evidence", "images"), exist_ok=True)
            img_path = os.path.join(tmpdir, "evidence", "images", "fake.png")
            with open(img_path, "wb") as f:
                f.write(b"\x89PNG\r\n\x1a\n")

            with open(os.path.join(tmpdir, "evidence_files.csv"), "a", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(["syn_img_01", "evidence/images/fake.png", "admin_ui", "2026-08-12T00:00:00Z"])

            media_json = os.path.join(tmpdir, "media_artifacts.json")
            with open(media_json, "w", encoding="utf-8") as f:
                json.dump({
                    "syn_img_01": [
                        {
                            "system_id": "search_service",
                            "resource_id": "search_9001",
                            "record_type": "SEARCH_INDEX_ENTRY",
                            "identifiers": {"user_id": "user_02", "email": "jordan@example.com"},
                            "state": "PRESENT",
                            "details": "Synthetic screenshot hit",
                        }
                    ]
                }, f)

            engine = AuditEngine(tmpdir, media_artifacts_path=media_json)
            res = engine.audit_request({
                "case_id": "case_media",
                "email": "jordan@example.com",
                "requested_at": "2026-08-01T00:00:00Z",
                "reported_status": "COMPLETE",
                "reported_at": "2026-08-05T00:00:00Z",
                "audit_at": "2026-08-15T00:00:00Z",
                "request_text": "Please delete my account permanently.",
            })
            self.assertEqual(res["deletion_status"], "INCOMPLETE")
            steps = json.loads(res["steps_json"])
            self.assertTrue(any(s["resource_id"] == "search_9001" and s["evidence_id"] == "syn_img_01" for s in steps))


if __name__ == "__main__":
    unittest.main()
