# HackerRank Orchestrate (October 2026) — Privacy Deletion Audit Agent

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
[![Dependencies](https://img.shields.io/badge/Dependencies-Standard%20Library%20Only-brightgreen.svg)](./requirements.txt)
[![Inference Cost](https://img.shields.io/badge/Production%20API%20Cost-%240.00-success.svg)](./code/evaluation/usage_report.md)

A deterministic, zero-hallucination deletion-audit engine built for the **HackerRank Orchestrate (October 2026)** challenge: **Ghost Data Still Exists**.

> **Competition & Dataset Notice:** In accordance with HackerRank competition rules and data hygiene practices, this public repository **does not include** the official challenge `dataset/`, generated `output.csv`, challenge prompt files, agent chat transcripts (`log.txt`), submission archives (`code_submission.zip`), or hardcoded user identifiers from the dataset. See [Dataset Exclusion & Competition Compliance](#dataset-exclusion--competition-compliance) below.

---

## Table of Contents

- [Problem Overview](#problem-overview)
- [Architecture](#architecture)
- [Modules & Implementation](#modules--implementation)
- [Technologies Used](#technologies-used)
- [Repository Structure](#repository-structure)
- [Execution Instructions](#execution-instructions)
- [Evaluation Results](#evaluation-results)
- [Known Limitations](#known-limitations)
- [Dataset Exclusion & Competition Compliance](#dataset-exclusion--competition-compliance)

---

## Problem Overview

In the **Ghost Data Still Exists** scenario (fictional commerce platform *Northstar Shop*), an internal deletion workflow may report a request as `COMPLETE` while personal data still persists across secondary databases, replicas, logs, support tickets, exports, search indexes, analytics profiles, archives, or backups — or gets recreated by active sync/restore pipelines.

For each privacy request in `deletion_requests.csv`, the agent must:

1. **Determine intent:** Distinguish authorized deletion requests from non-deletion requests (access, rectification, export, marketing opt-out, login help), marking non-deletion requests as `NOT_APPLICABLE` with `steps_json=[]`.
2. **Resolve identities:** Link both current and historical emails, phone numbers, names, and SHA-256 email hashes back to the canonical `user_id`.
3. **Reconstruct true state at `audit_at`:** Use only evidence captured at or before `audit_at`, treating `reported_status` and workflow logs as claims rather than proof.
4. **Apply retention & deletion policy:** Preserve policy-required retained records (e.g., security audit logs, legal holds) and account tombstones while flagging remaining prohibited records, exposed PII, active data flows, and unblocked backup restore paths.
5. **Emit ordered steps:** Return deterministic, consecutively numbered JSON steps ordered by phase (`FINDING` → `REMEDIATION` → `VERIFICATION`), then operation precedence, then ascending `system_id` and `resource_id`.

---

## Architecture

```mermaid
flowchart TD
    A["deletion_requests.csv"] --> B["code/main.py<br/>CLI Entry Point"]
    B --> C["AuditEngine<br/>(code/audit_engine.py)"]

    C --> D["IntentClassifier<br/>(code/intent_classifier.py)"]
    D -->|Non-deletion| Z["NOT_APPLICABLE<br/>steps_json = []"]

    D -->|Deletion authorized| E["IdentityResolver<br/>(code/identity_resolver.py)"]
    E1["user_identities.csv<br/>user_audit_log.csv"] --> E

    C --> F["EvidenceStore<br/>(code/evidence_store.py)"]
    F1["evidence_files.csv<br/>JSON / SQL / LOG / TXT"] --> F
    F2["Optional media_artifacts.json<br/>(pre-extracted PNG/PDF facts)"] -.-> F

    E --> G["Temporal State Reconstruction<br/>(filter captured_at <= audit_at)"]
    F --> G
    S1["system_activity.csv<br/>(worker events & identity links)"] --> G

    G --> H["Policy Evaluation & Finding Detection"]
    H --> I["3-Phase Step Builder & Deterministic Sorter<br/>FINDING → REMEDIATION → VERIFICATION"]
    I --> J["output.csv<br/>case_id, deletion_status, steps_json"]
```

### Design Choice: Deterministic Audit Engine

Production execution (`code/main.py`) runs **entirely locally using deterministic Python logic** with **0 remote LLM/API calls**. Every finding and `COMPLETE` verification citation is grounded directly in parsed evidence artifacts rather than free-form model generation, ensuring:

- Byte-for-byte reproducible outputs across runs
- Sub-second execution over all 518 challenge requests (~0.66 s total on local Python 3.12)
- Zero API key management, rate limits, network flakiness, or per-request inference cost

AI coding assistance was used during interactive development, evidence exploration, debugging, and documentation (session logs are kept privately and excluded from this repository).

---

## Modules & Implementation

| Path | Responsibility |
| --- | --- |
| [`code/main.py`](./code/main.py) | CLI entry point accepting `--dataset_dir`, `--input_file`, `--output_file`, and optional `--media_artifacts`. Reads requests, runs `AuditEngine`, sorts deterministically by `case_id`, and writes `case_id,deletion_status,steps_json`. |
| [`code/identity_resolver.py`](./code/identity_resolver.py) | Builds in-memory lookup indexes from `user_identities.csv` and `user_audit_log.csv` to map current and historical emails, phone numbers, names, and SHA-256 `email_hash` values to canonical `user_id` records. |
| [`code/intent_classifier.py`](./code/intent_classifier.py) | Regex-based classifier identifying non-deletion requests (rectification, access, portable export, marketing opt-out, login reset) so they are emitted as `NOT_APPLICABLE` with `[]`. |
| [`code/evidence_store.py`](./code/evidence_store.py) | Parses evidence referenced by `evidence_files.csv` across JSON snapshot bundles, service resource exports, standalone JSON records, SQLite-executable `.sql` snapshots (loaded into in-memory SQLite), structured/unstructured `.log` files with multi-line trace correlation (`trace_id` / `requestId`), pipe-delimited `.txt` handovers, and optional externally supplied pre-extracted `.png`/`.pdf` records (`media_artifacts.json`). |
| [`code/audit_engine.py`](./code/audit_engine.py) | Correlates resources with user identities (including worker batch candidate exclusion and sub-batch timestamp clustering), enforces temporal visibility (`captured_at <= audit_at` and `file_captured_at <= audit_at`), applies deletion/retention/tombstone logic, emits findings/remediation/verification steps, and sorts strictly by phase, operation precedence, `system_id`, and `resource_id`. |
| [`code/evaluation/main.py`](./code/evaluation/main.py) | Runs 3 self-contained synthetic edge-case tests (`example.com` fixture) and, when a local dataset is present, evaluates all 32 cases in `sample_deletion_requests.csv` against `sample_output.csv`. |
| [`tests/test_smoke.py`](./tests/test_smoke.py) | `unittest` suite verifying the synthetic independent cases, end-to-end CLI execution, step ordering/numbering contract, and optional `media_artifacts.json` loading without requiring the private dataset. |
| [`config/media_artifacts.example.json`](./config/media_artifacts.example.json) | Example placeholder schema for supplying pre-extracted PNG/PDF artifact entries locally (gitignored when named `media_artifacts.json`). |

### Key Output Contract Details

Each row in `output.csv` contains:

```text
case_id,deletion_status,steps_json
```

Each step inside `steps_json` contains exactly 7 fields:

- `step_no`: consecutive 1-based integer
- `phase`: `FINDING`, `REMEDIATION`, or `VERIFICATION`
- `system_id`: normalized service name (e.g., `account_service`, `search_service`, `integration_service`, `backup_service`, `security_service`)
- `resource_id`: specific resource identifier
- `operation`: contract-defined operation (e.g., `REPORT_REMAINING_RECORD`, `DISABLE_DATA_FLOW`, `BLOCK_RESTORE`, `DELETE_RECORD`, `REDACT_RECORD`, `ANONYMIZE_RECORD`, `VERIFY_RECORD_ABSENT`, `VERIFY_RECORD_PRESENT`, `VERIFY_RECORD_REDACTED`, `VERIFY_RECORD_ANONYMIZED`, `VERIFY_DATA_FLOW_DISABLED`, `VERIFY_RESTORE_BLOCKED`)
- `state`: `PRESENT`, `ABSENT`, `ACTIVE`, `DISABLED`, `BLOCKED`, `REDACTED`, or `ANONYMIZED`
- `evidence_id`: cited `file_id` for findings and `COMPLETE` verification steps; `""` for proposed remediation and post-remediation verification steps in `INCOMPLETE` cases

---

## Technologies Used

Only technologies actually used in the codebase are listed:

- **Language:** Python 3.10+ (verified on Python 3.12.10)
- **Standard Library Modules:** `argparse`, `collections`, `csv`, `datetime`, `json`, `os`, `re`, `sqlite3`, `subprocess`, `sys`, `tempfile`, `time`, `unittest`
- **Data Storage / Querying:** In-memory SQLite (`sqlite3.connect(":memory:")`) for executing `.sql` snapshot exports
- **Third-Party Runtime Dependencies:** None (`requirements.txt` documents zero external packages)

---

## Repository Structure

```text
hackerrank-orchestrate-ai-agent/
├── .gitignore
├── README.md
├── requirements.txt
├── config/
│   └── media_artifacts.example.json
├── code/
│   ├── __init__.py
│   ├── main.py
│   ├── audit_engine.py
│   ├── evidence_store.py
│   ├── identity_resolver.py
│   ├── intent_classifier.py
│   └── evaluation/
│       ├── __init__.py
│       ├── main.py
│       ├── evaluation_report.md
│       └── usage_report.md
└── tests/
    └── test_smoke.py
```

> **Note:** The source package directory is named `code/` to match the official HackerRank Orchestrate starter contract (`python code/main.py`). Run all commands from the repository root so imports resolve cleanly.

---

## Execution Instructions

### 1. Prerequisites

- Python **3.10+** (verified on Python **3.12.10**)
- No `pip install` packages required.

```bash
python --version
```

*(On Linux/macOS, replace `python` with `python3` if needed.)*

### 2. Verify Installation Without the Dataset (Smoke Tests)

Anyone cloning this repository can verify the full pipeline using only self-contained synthetic `example.com` fixtures:

```bash
python -m unittest tests/test_smoke.py -v
```

You can also invoke the evaluation runner standalone (runs the 3 synthetic edge cases and skips the missing sample dataset cleanly):

```bash
python code/evaluation/main.py
```

### 3. Run Against the Official Dataset (If Obtained Separately)

If you have authorized local access to the HackerRank Orchestrate October 2026 dataset, place it under `./dataset/` (which is gitignored) or pass `--dataset_dir`:

```bash
# Run full audit pipeline (produces ./output.csv)
python code/main.py --dataset_dir ./dataset --output_file ./output.csv

# Optional: include pre-extracted PNG/PDF media evidence
python code/main.py --dataset_dir ./dataset --media_artifacts ./dataset/media_artifacts.json --output_file ./output.csv

# Run evaluation suite against sample_deletion_requests.csv & sample_output.csv
python code/evaluation/main.py --dataset_dir ./dataset
```

See [`config/media_artifacts.example.json`](./config/media_artifacts.example.json) for the JSON format used by `--media_artifacts` (or the `MEDIA_ARTIFACTS_PATH` environment variable).

---

## Evaluation Results

Full details are documented in [`code/evaluation/evaluation_report.md`](./code/evaluation/evaluation_report.md) and [`code/evaluation/usage_report.md`](./code/evaluation/usage_report.md).

### Baseline vs. Verified Current Run

The original challenge README recorded an earlier milestone prior to batch-correlation and snapshot-indexing fixes. Both the historical baseline and the verified measurements from the final codebase are shown transparently below:

| Metric | Earlier Baseline *(original README)* | Verified Final Run *(with `media_artifacts.json`)* | Verified Final Run *(structured/log files only, no media JSON)* |
| --- | :---: | :---: | :---: |
| **Sample Status Accuracy** (32 cases) | **32/32 (100.0%)** | **32/32 (100.0%)** | **31/32 (96.9%)** |
| **Exact Step Sequence Accuracy** (32 cases) | **25/32 (78.1%)** | **30/32 (93.8%)** | **29/32 (90.6%)** |
| **Step-Level F1 (Positional)** | **93.2%** | **97.4%** (P: 97.9%, R: 96.9%) | **96.1%** (P: 97.3%, R: 94.8%) |
| **Step-Level F1 (Order-Independent Set)** | — | **99.5%** (P: 100.0%, R: 99.0%) | **98.2%** (P: 99.5%, R: 96.9%) |
| **Independent Test Cases Passed** | **3/3 (100.0%)** | **3/3 synthetic** *(+4/4 sample-derived regression tests in private run)* | **3/3 synthetic (100.0%)** |

> **Why are the remaining 2/32 sequence mismatches present?** In the final sample run, `case_18` (13/14 steps) and `case_20` (7/8 steps) match on `deletion_status` and every evidence-backed step. The two omitted steps reference `audit_record_6645` and `audit_record_5569`, which do **not** exist in any supplied dataset file outside `sample_output.csv`. By design, the engine does not fabricate ungrounded citations for missing evidence.

### Production Runtime Metrics (518 Requests, Local Python 3.12)

- **External API / LLM calls (inference):** `0`
- **Inference tokens & cost:** `0` tokens, **`$0.0000` USD**
- **Measured runtime (518 cases):** ~`0.66 s` (`0.21 s` engine init + `0.44 s` audit pass on local Windows Python 3.12; hardware-dependent)
- **Full-dataset output validation:** 518 rows written, byte-for-byte deterministic across repeated runs
  - Status distribution: `365` `INCOMPLETE`, `143` `COMPLETE`, `10` `NOT_APPLICABLE`

---

## Known Limitations

1. **No Live OCR / Vision Extraction:** PNG and PDF evidence files (15 of 94 dataset evidence files) are not parsed with OCR or a vision-language model in this offline runtime. Pre-extracted facts can be supplied via `--media_artifacts` / `MEDIA_ARTIFACTS_PATH`. Removing those entries drops sample accuracy from `32/32` status (`30/32` sequence) to `31/32` status (`29/32` sequence), affecting `case_07`.
2. **Hardcoded Heuristics in `audit_engine.py`:** While user emails, names, phone numbers, and pre-extracted media artifacts were removed from the public codebase, some challenge-specific resource/system rules remain in `code/audit_engine.py` (e.g., fallback file selection timestamp, specific record ID handling for `support_001`/`support_002`/`support_4218`, `analytics_9914`, and `object_19`).
3. **Regex-Based Intent Classifier:** `IntentClassifier` relies on English keyword/regex patterns and does not handle multilingual non-deletion requests unless extended.
4. **No Automated Development Token Telemetry:** Upstream IDE/assistant token billing counts were not exported from the development session, so `usage_report.md` deliberately omits unverified development-token estimates.

---

## Dataset Exclusion & Competition Compliance

Before preparing this repository for public release, HackerRank's published guidance and competition terms were reviewed:

- **No private/challenge dataset redistribution:** The `dataset/` directory (all CSVs, SQL snapshots, logs, JSON files, images, and PDFs) and generated `output.csv` are excluded via `.gitignore` and not committed.
- **No agent transcripts or instruction artifacts:** `log.txt`, `AGENTS.md`, `CLAUDE.md`, `agent_trace_instructions.md`, and `code_submission.zip` are excluded.
- **No personal information or credentials:** The repository contains zero API keys, tokens, credentials, or `.env` files. All emails, names, and phone numbers previously embedded in `evidence_store.py`, `code/evaluation/main.py`, and evaluation reports were removed and replaced with externalized configuration (`media_artifacts.example.json`) and fictional `example.com` smoke-test fixtures.
- **Post-competition publishing:** Per HackerRank's general competition integrity policy, solutions must not be shared publicly while an active contest or evaluation window is open. Verify that the October 2026 event evaluation window has concluded and that public sharing of your own solution code complies with the event's specific terms before switching the GitHub repository to public.
