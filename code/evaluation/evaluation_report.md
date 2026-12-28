# Evaluation Report: Privacy Deletion Audit Agent

## Executive Summary

This report documents measured performance for the **HackerRank Orchestrate (October 2026) — Ghost Data Still Exists** deletion-audit agent across the 32 sample cases (`sample_deletion_requests.csv` vs. `sample_output.csv`) and independent test cases.

> **Transparency Note:** Earlier project documentation reported an intermediate pre-fix baseline (`32/32` status, `25/32` exact sequence, `93.2%` step-level F1, `3/3` independent tests). Following batch-correlation, snapshot-indexing, and sub-batch clustering improvements, the verified final run achieves higher accuracy (`30/32` exact sequence, `97.4%` positional step-level F1, `99.5%` order-independent set F1). Both sets of metrics are documented below without altering or inventing results.

### Metrics Summary

| Metric | Earlier Baseline *(original README)* | Final Verified Run *(with `media_artifacts.json`)* | Final Verified Run *(structured/log files only)* |
| :--- | :---: | :---: | :---: |
| **Case-Level Status Accuracy** | 32/32 (100.0%) | **32/32 (100.0%)** | 31/32 (96.9%) |
| **Exact Step Sequence Accuracy** | 25/32 (78.1%) | **30/32 (93.8%)** | 29/32 (90.6%) |
| **Step-Level Precision (Positional)** | — | **97.9%** (187/191) | 97.3% (183/188) |
| **Step-Level Recall (Positional)** | — | **96.9%** (187/193) | 94.8% (183/193) |
| **Step-Level F1 (Positional)** | 93.2% | **97.4%** | 96.1% |
| **Step-Level F1 (Order-Independent Set)** | — | **99.5%** (P: 100.0%, R: 99.0%) | 98.2% (P: 99.5%, R: 96.9%) |
| **Independent Test Cases Passed** | 3/3 (100.0%) | **3/3 synthetic** *(+4/4 sample-derived regression tests in private run)* | **3/3 synthetic (100.0%)** |

---

## 1. Case-Level Deletion-Status Accuracy

The agent assigns one of three contract statuses:

- `COMPLETE`: All relevant records are absent, redacted, or anonymized as required; policy-retained records remain present; no active sync/data flows or unblocked restore paths remain.
- `INCOMPLETE`: At least one prohibited remaining record, exposed PII field, active data flow, or unblocked restore point exists at `audit_at`.
- `NOT_APPLICABLE`: Non-deletion request (access, rectification, export, marketing opt-out, login help), producing `steps_json=[]`.

| Configuration | Correct / Total | Accuracy |
| :--- | :---: | :---: |
| Final run with pre-extracted `media_artifacts.json` | 32 / 32 | **100.0%** |
| Final run with structured/log evidence only | 31 / 32 | **96.9%** (`case_07` affected) |

---

## 2. Step-Level and Field-Level Accuracy

Each step conforms strictly to the 7-field contract tuple:
`(step_no, phase, operation, system_id, resource_id, state, evidence_id)`

### Aligned Positional Field Accuracy (Final Run with `media_artifacts.json`)

| Field | Description | Accuracy |
| :--- | :--- | :---: |
| `step_no` | Consecutive 1-indexed numbering | **100.0%** |
| `phase` | `FINDING`, `REMEDIATION`, `VERIFICATION` | **100.0%** |
| `operation` | Canonical operation code | **97.9%** |
| `system_id` | Normalized service identifier | **97.9%** |
| `resource_id` | Evidence-grounded resource identifier | **97.9%** |
| `state` | Target or observed resource state | **97.9%** |
| `evidence_id` | `file_id` citation (`""` for future remediation/verification) | **100.0%** |

### Aligned Positional Field Accuracy (Structured/Log Evidence Only)

| Field | Accuracy |
| :--- | :---: |
| `step_no` | **100.0%** |
| `phase` | **99.5%** |
| `operation` | **97.3%** |
| `system_id` | **97.3%** |
| `resource_id` | **97.3%** |
| `state` | **97.3%** |
| `evidence_id` | **99.5%** |

*Note:* Positional F1 penalizes index shifts whenever a single step is omitted earlier in a sequence (e.g., `case_18` omits 1 step at index 11, shifting indices 11–13; `case_20` omits 1 step at index 7, shifting index 7). On an order-independent set basis (excluding `step_no`), the final run with `media_artifacts.json` matches **191/191** predicted steps (100.0% precision) and **191/193** ground-truth steps (99.0% recall, **99.5% F1**).

---

## 3. Sequence Accuracy & Contract Adherence

- **Earlier baseline (original README):** 25 / 32 (78.1%)
- **Final verified run (with `media_artifacts.json`):** **30 / 32 (93.8%)**
- **Final verified run (without `media_artifacts.json`):** 29 / 32 (90.6%)

All generated step sequences obey:
1. Phase ordering: `FINDING` → `REMEDIATION` → `VERIFICATION`
2. Operation precedence within each phase per specification
3. Secondary ascending lexicographical sort by `system_id`, then `resource_id`
4. Consecutive 1-indexed `step_no` values with no gaps

---

## 4. Independent Evaluation Test Cases

In the sanitized public repository, [`code/evaluation/main.py`](./main.py) runs **3 self-contained synthetic test cases** built on fictional `example.com` fixtures (no dataset files or emails required):

| Case ID | Scenario Tested | Expected | Predicted | Result |
| :--- | :--- | :---: | :---: | :---: |
| `synthetic_custom_01` | Non-deletion rectification request (profile update, do not delete) | `NOT_APPLICABLE` | `NOT_APPLICABLE` | **PASSED** |
| `synthetic_custom_02` | Historical email resolution with active data flow + unblocked backup restore risk at earlier `audit_at` | `INCOMPLETE` | `INCOMPLETE` | **PASSED** |
| `synthetic_custom_03` | Temporal supersession: later snapshot disables data flow and blocks restore path by later `audit_at` | `COMPLETE` | `COMPLETE` | **PASSED** |

All 3 synthetic cases pass in under 1 ms each. During private evaluation against the competition dataset, 4 additional sample-derived regression checks also passed (7/7 total); those dataset-bound cases were removed from this public repository so no challenge emails or records are published.

---

## 5. Failure Analysis and Improvements Made

1. **Nested search documents:** JSON/SQL extractors were updated to unpack nested `document` objects to recover `display_name`, `email`, and `customer_reference`.
2. **Temporal snapshot bundling:** Snapshot bundles can contain multiple collections captured at different times; inner `captured_at` timestamps are now used instead of only outer file timestamps.
3. **Temporal supersession at `audit_at`:** Evidence visibility is strictly constrained to `captured_at <= audit_at` and `file_captured_at <= audit_at`, choosing the latest state observation available at `audit_at`.
4. **Cross-service trace correlation:** Multi-line log traces are grouped by `trace_id` / `requestId` to join identity-bearing query-start lines with resource-bearing completion lines.
5. **Non-deletion intent filtering:** Regex rules in `intent_classifier.py` prevent non-deletion requests (access, correction, export, opt-out, login reset) from being audited as erasure failures.
6. **Batch candidate account exclusion (`case_31`):** When multiple requests share a worker batch, accounts already resolved to other users are excluded before selecting candidates.
7. **Snapshot bundle profile indexing (`case_25`, `case_26`):** Pre-indexing `customer_profiles` snapshots across `evidence/records/` eliminated ambiguous fallback allocations.
8. **Service export evidence correlation (`case_28`, `case_29`):** Candidate accounts observed directly in evidence exports are prioritized over unverified activity-only candidates, with sequential allocation tracking across batches.
9. **Worker sub-batch timestamp clustering (`case_23`):** Pure failed event clusters are separated from mixed success/failure clusters when resolving `NOT_STARTED` requests.
10. **Ungrounded ground-truth record analysis (`case_18`, `case_20`):** Automated search across all 94 dataset files (excluding `sample_output.csv`) confirmed that `audit_record_6645` and `audit_record_5569` do not exist anywhere in the supplied evidence. The engine intentionally refuses to fabricate citations for non-existent evidence, accounting for the 2 remaining sequence differences (`30/32`).
11. **Public-release sanitization & externalized media config:** Hardcoded PNG/PDF extractions (which contained fictional dataset emails/names/phones) were removed from `evidence_store.py` and replaced with an external optional JSON loader (`--media_artifacts` / `MEDIA_ARTIFACTS_PATH`).

---

## 6. Full-Dataset Verification (518 Requests)

Verified against the local `dataset/deletion_requests.csv` (518 cases, `case_33`–`case_550`):

- Row count: **518** data rows (+ header `case_id,deletion_status,steps_json`)
- Status distribution: **365** `INCOMPLETE`, **143** `COMPLETE`, **10** `NOT_APPLICABLE`
- Determinism: Identical SHA-256 hash across independent repeated runs (`output.csv` is excluded from git)
