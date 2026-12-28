"""
Evidence Store: Parses and indexes multi-modal evidence files listed in
evidence_files.csv (.json, .sql, .log, .txt, and optional pre-extracted
.png/.pdf entries supplied via an external JSON manifest).

Note: This offline deterministic runtime does not invoke OCR or vision models
directly. To include extracted facts from PNG/PDF artifacts, pass a JSON file
matching config/media_artifacts.example.json via MEDIA_ARTIFACTS_PATH,
--media_artifacts, or <dataset_dir>/media_artifacts.json.
"""

import csv
import json
import os
import re
import sqlite3
from collections import defaultdict


class EvidenceStore:
    def __init__(self, dataset_dir, media_artifacts_path=None):
        self.dataset_dir = dataset_dir
        self.media_artifacts_path = media_artifacts_path or os.environ.get("MEDIA_ARTIFACTS_PATH")
        self.manifest = {}
        self.files_by_id = {}
        self.media_artifacts = {}
        # Structured index of records:
        # key: identifier (user_id, email, phone, hash) -> list of record observations
        self.records_by_identifier = defaultdict(list)
        # key: resource_id -> list of record observations
        self.records_by_resource = defaultdict(list)
        # All parsed evidence items
        self.evidence_items = []

        self._load_media_artifacts()
        self._load_manifest()
        self._load_all_evidence()

    def _load_media_artifacts(self):
        candidates = []
        if self.media_artifacts_path:
            candidates.append(self.media_artifacts_path)
        else:
            candidates.append(os.path.join(self.dataset_dir, "media_artifacts.json"))

        for path in candidates:
            if path and os.path.exists(path):
                try:
                    with open(path, encoding="utf-8") as f:
                        data = json.load(f)
                    if isinstance(data, dict):
                        self.media_artifacts = {
                            k: v for k, v in data.items() if not k.startswith("_") and isinstance(v, list)
                        }
                except (OSError, json.JSONDecodeError):
                    self.media_artifacts = {}
                break

    def _load_manifest(self):
        manifest_path = os.path.join(self.dataset_dir, "evidence_files.csv")
        if not os.path.exists(manifest_path):
            return
        with open(manifest_path, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                self.manifest[r["file_id"]] = r
                self.files_by_id[r["file_id"]] = r

    def _add_record(self, file_id, captured_at, system_id, resource_id, record_type,
                    identifiers, state, details, raw=None):
        if not resource_id and not identifiers:
            return
        file_cap = self.manifest.get(file_id, {}).get("captured_at", captured_at)
        item = {
            "file_id": file_id,
            "captured_at": captured_at,
            "file_captured_at": file_cap,
            "system_id": system_id,
            "resource_id": resource_id,
            "record_type": record_type,
            "identifiers": {
                k: v.lower() if isinstance(v, str) and "@" in v else v
                for k, v in identifiers.items()
                if v is not None
            },
            "state": state,
            "details": details,
            "raw": raw,
        }
        self.evidence_items.append(item)
        if resource_id:
            self.records_by_resource[resource_id].append(item)
        for _id_type, val in identifiers.items():
            if val:
                key = str(val).lower().strip()
                self.records_by_identifier[key].append(item)

    def _load_all_evidence(self):
        for file_id, finfo in self.manifest.items():
            rel_path = finfo["file_path"]
            abs_path = os.path.join(self.dataset_dir, rel_path)
            captured_at = finfo["captured_at"]
            origin = finfo["origin"]

            if not os.path.exists(abs_path):
                continue

            ext = os.path.splitext(rel_path)[1].lower()

            if ext == ".json":
                self._parse_json(file_id, captured_at, origin, abs_path)
            elif ext == ".sql":
                self._parse_sql(file_id, captured_at, origin, abs_path)
            elif ext in (".log", ".txt"):
                self._parse_log_or_txt(file_id, captured_at, origin, abs_path)
            elif ext in (".png", ".pdf"):
                self._parse_image_or_pdf(file_id, captured_at, origin, abs_path)

    def _parse_json(self, file_id, captured_at, origin, abs_path):
        try:
            with open(abs_path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return

        # 1. records_assurance_snapshot_bundle
        if "snapshots" in data:
            for s in data["snapshots"]:
                store = s.get("data_store")
                s_captured_at = s.get("captured_at") or captured_at
                for r in s.get("records", []):
                    res_id = r.get("resource_id")
                    rec_type = r.get("record_type") or s.get("collection")
                    doc = r.get("document") or {}
                    idents = {
                        "user_id": (
                            r.get("subject_reference")
                            or r.get("user_id")
                            or r.get("customer_reference")
                            or doc.get("customer_reference")
                            or doc.get("user_id")
                        ),
                        "email": (
                            r.get("email")
                            or r.get("requester_email")
                            or r.get("owner_email")
                            or doc.get("email")
                        ),
                        "phone": (
                            r.get("phone")
                            or r.get("requester_phone")
                            or r.get("owner_phone")
                            or doc.get("phone")
                        ),
                        "name": (
                            r.get("name")
                            or r.get("full_name")
                            or r.get("requester_name")
                            or doc.get("display_name")
                        ),
                    }
                    if "lookup_value" in r:
                        idents["lookup_value"] = r["lookup_value"]

                    state = "PRESENT"
                    if r.get("result") == "NOT_FOUND" or r.get("status") == "NOT_FOUND":
                        state = "ABSENT"

                    if r.get("account_status") == "DELETED":
                        if not r.get("name") and not r.get("email") and not r.get("phone") and not r.get("email_hash"):
                            state = "REDACTED"
                        else:
                            state = "PRESENT_EXPOSED"

                    sys_id = r.get("system") or store
                    self._add_record(file_id, s_captured_at, sys_id, res_id, rec_type, idents, state, r, r)

        # 2. service_resource_export
        elif "service_exports" in data:
            se = data["service_exports"]
            if "account_service" in se:
                for pl in se["account_service"].get("profile_lookups", []):
                    res_id = pl.get("resource_id")
                    prof = pl.get("profile")
                    status_code = pl.get("status_code")
                    state = "ABSENT" if status_code == 404 or prof is None else "PRESENT"
                    idents = {}
                    if prof:
                        idents = {
                            "user_id": prof.get("customer_reference"),
                            "email": prof.get("email"),
                            "phone": prof.get("phone"),
                            "name": prof.get("full_name"),
                        }
                    self._add_record(file_id, captured_at, "account_service", res_id, "USER_PROFILE", idents, state, pl, pl)

            if "analytics_platform" in se:
                for ap in se["analytics_platform"].get("profiles", []):
                    res_id = ap.get("resource_id")
                    has_pii = bool(ap.get("email") or ap.get("phone") or ap.get("email_hash"))
                    state = "PRESENT_EXPOSED" if has_pii else "ANONYMIZED"
                    idents = {
                        "user_id": ap.get("customer_reference"),
                        "email": ap.get("email"),
                        "phone": ap.get("phone"),
                    }
                    self._add_record(file_id, captured_at, "analytics_platform", res_id, "ANALYTICS_PROFILE", idents, state, ap, ap)

            if "backup_service" in se:
                for be in se["backup_service"].get("restore_entries", []):
                    res_id = be.get("resource_id")
                    allowed = be.get("restore_allowed", True)
                    state = "ACTIVE" if allowed else "BLOCKED"
                    idents = {
                        "user_id": be.get("customer_reference"),
                        "email": be.get("customer_email"),
                    }
                    self._add_record(file_id, captured_at, "backup_service", res_id, "BACKUP_ARCHIVE", idents, state, be, be)

            if "export_service" in se:
                for exp in se["export_service"].get("exports", []):
                    res_id = exp.get("resource_id")
                    idents = {
                        "user_id": exp.get("customer_reference"),
                        "email": exp.get("owner_email"),
                        "phone": exp.get("owner_phone"),
                    }
                    self._add_record(file_id, captured_at, "export_service", res_id, "USER_EXPORT", idents, "PRESENT", exp, exp)

            if "integration_service" in se:
                for conn in se["integration_service"].get("connectors", []):
                    res_id = conn.get("resource_id")
                    enabled = conn.get("enabled", False)
                    state = "ACTIVE" if enabled else "DISABLED"
                    idents = {
                        "user_id": conn.get("customer_reference"),
                        "email": conn.get("customer_email"),
                    }
                    self._add_record(file_id, captured_at, "integration_service", res_id, "DATA_FLOW", idents, state, conn, conn)

            if "search_service" in se:
                for sq in se["search_service"].get("index_queries", []):
                    res_id = sq.get("resource_id")
                    total = sq.get("hits", {}).get("total", 0)
                    docs = sq.get("hits", {}).get("documents", [])
                    state = "PRESENT" if total > 0 else "ABSENT"
                    idents = {"query": sq.get("query")}
                    if docs:
                        d0 = docs[0]
                        idents["email"] = d0.get("email")
                        idents["user_id"] = d0.get("customer_reference")
                    self._add_record(file_id, captured_at, "search_service", res_id, "SEARCH_INDEX_ENTRY", idents, state, sq, sq)

            if "security_service" in se:
                for ar in se["security_service"].get("audit_records", []):
                    res_id = ar.get("resource_id")
                    idents = {"user_id": ar.get("subject_reference")}
                    self._add_record(file_id, captured_at, "security_service", res_id, "SECURITY_AUDIT_LOG", idents, "PRESENT", ar, ar)

            if "support_platform" in se:
                for tk in se["support_platform"].get("tickets", []):
                    res_id = tk.get("resource_id")
                    has_pii = bool(tk.get("requester_email") or tk.get("requester_name") or tk.get("requester_phone"))
                    state = "PRESENT_EXPOSED" if has_pii else "REDACTED"
                    idents = {
                        "user_id": tk.get("customer_reference"),
                        "email": tk.get("requester_email"),
                        "name": tk.get("requester_name"),
                        "phone": tk.get("requester_phone"),
                    }
                    self._add_record(file_id, captured_at, "support_platform", res_id, "SUPPORT_MESSAGE", idents, state, tk, tk)

        # 3. Standalone JSON files
        elif "records" in data:
            for r in data["records"]:
                res_id = r.get("resource_id")
                sys_id = r.get("system")
                rec_type = r.get("record_type")
                result = r.get("result")

                if not sys_id and res_id and res_id.startswith("analytics_"):
                    sys_id = "analytics_platform"
                    rec_type = "ANALYTICS_PROFILE"
                    has_pii = bool(r.get("email") or r.get("phone") or r.get("user_id") or r.get("email_hash"))
                    state = "PRESENT_EXPOSED" if has_pii else "ANONYMIZED"
                    idents = {
                        "user_id": r.get("user_id"),
                        "email": r.get("email"),
                        "phone": r.get("phone"),
                    }
                    self._add_record(file_id, captured_at, sys_id, res_id, rec_type, idents, state, r, r)
                    continue

                if not sys_id and res_id and res_id.startswith("export_"):
                    sys_id = "export_service"
                    rec_type = "USER_EXPORT"
                    avail = r.get("download_available", False)
                    state = "PRESENT" if avail else "ABSENT"
                    idents = {"email": r.get("owner_email")}
                    self._add_record(file_id, captured_at, sys_id, res_id, rec_type, idents, state, r, r)
                    continue

                state = "PRESENT"
                if result == "NOT_FOUND":
                    state = "ABSENT"
                idents = {
                    "subject": r.get("subject_reference") or r.get("lookup_value")
                }
                sub = idents["subject"]
                if sub:
                    if "@" in sub:
                        idents["email"] = sub
                    elif sub.startswith("user_"):
                        idents["user_id"] = sub

                self._add_record(file_id, captured_at, sys_id, res_id, rec_type, idents, state, r, r)

    def _parse_sql(self, file_id, captured_at, origin, abs_path):
        try:
            with open(abs_path, encoding="utf-8") as f:
                sql = f.read()
            conn = sqlite3.connect(":memory:")
            conn.executescript(sql)
            cur = conn.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table';")
            tables = [r[0] for r in cur.fetchall()]

            for t in tables:
                if t == "snapshot_scope":
                    continue
                cur.execute(f'PRAGMA table_info("{t}");')
                cols = [c[1] for c in cur.fetchall()]
                cur.execute(f'SELECT * FROM "{t}";')
                rows = cur.fetchall()

                for row in rows:
                    rdict = dict(zip(cols, row))
                    res_id = rdict.get("resource_id")

                    sys_id = "unknown"
                    rec_type = "unknown"
                    state = "PRESENT"

                    if "record_json" in rdict and rdict["record_json"]:
                        try:
                            rj = json.loads(rdict["record_json"])
                        except Exception:
                            rj = {}
                        sys_id = rdict.get("origin_system") or "unknown"
                        rec_type = rdict.get("collection_name") or "unknown"

                        if sys_id == "account_service":
                            if rj.get("account_status") == "DELETED":
                                state = "REDACTED"
                        elif sys_id == "analytics_platform":
                            has_pii = bool(rj.get("email") or rj.get("phone") or rj.get("email_hash") or rj.get("user_id"))
                            state = "PRESENT_EXPOSED" if has_pii else "ANONYMIZED"
                        elif sys_id == "support_platform":
                            has_pii = bool(rj.get("requester_email") or rj.get("requester_name") or rj.get("requester_phone") or rj.get("uploaded_by"))
                            state = "PRESENT_EXPOSED" if has_pii else "REDACTED"
                        elif sys_id == "integration_service":
                            en = rj.get("enabled")
                            state = "ACTIVE" if en in (1, "1", True, "true", "TRUE") else "DISABLED"
                        elif sys_id == "backup_service":
                            res_ok = rj.get("restore_allowed")
                            state = "ACTIVE" if res_ok in (1, "1", True, "true", "TRUE") else "BLOCKED"

                        doc = rj.get("document") or {}
                        idents = {
                            "user_id": rj.get("user_id") or rj.get("customer_reference") or rj.get("subject_reference") or doc.get("customer_reference") or doc.get("user_id"),
                            "email": rj.get("email") or rj.get("requester_email") or rj.get("customer_email") or rj.get("owner_email") or rj.get("uploaded_by") or doc.get("email"),
                            "phone": rj.get("phone") or rj.get("requester_phone") or rj.get("owner_phone") or doc.get("phone"),
                            "name": rj.get("full_name") or rj.get("requester_name") or rj.get("display_name") or doc.get("display_name"),
                        }
                        self._add_record(file_id, captured_at, sys_id, res_id, rec_type, idents, state, rj, rj)
                        continue

                    if "customer_profiles" in t:
                        sys_id = "account_service"
                        rec_type = "USER_PROFILE"
                        if rdict.get("account_status") == "DELETED":
                            state = "REDACTED"
                    elif "search" in t:
                        sys_id = "search_service"
                        rec_type = "SEARCH_INDEX_ENTRY"
                    elif "analytics" in t:
                        sys_id = "analytics_platform"
                        rec_type = "ANALYTICS_PROFILE"
                        has_pii = bool(rdict.get("email") or rdict.get("phone") or rdict.get("email_hash"))
                        state = "PRESENT_EXPOSED" if has_pii else "ANONYMIZED"
                    elif "support" in t:
                        sys_id = "support_platform"
                        rec_type = "SUPPORT_MESSAGE"
                        has_pii = bool(rdict.get("requester_email") or rdict.get("requester_name") or rdict.get("requester_phone"))
                        state = "PRESENT_EXPOSED" if has_pii else "REDACTED"
                    elif "export" in t:
                        sys_id = "export_service"
                        rec_type = "USER_EXPORT"
                    elif "connector" in t or "subscription" in t:
                        sys_id = "integration_service"
                        rec_type = "DATA_FLOW"
                        en = rdict.get("enabled")
                        state = "ACTIVE" if en in (1, "1", True, "true", "TRUE") else "DISABLED"
                    elif "backup" in t:
                        sys_id = "backup_service"
                        rec_type = "BACKUP_ARCHIVE"
                        res_ok = rdict.get("restore_allowed")
                        state = "ACTIVE" if res_ok in (1, "1", True, "true", "TRUE") else "BLOCKED"
                    elif "security_audit" in t:
                        sys_id = "security_service"
                        rec_type = "SECURITY_AUDIT_LOG"

                    idents = {
                        "user_id": rdict.get("user_id") or rdict.get("customer_reference") or rdict.get("subject_reference"),
                        "email": rdict.get("email") or rdict.get("requester_email") or rdict.get("customer_email") or rdict.get("owner_email"),
                        "phone": rdict.get("phone") or rdict.get("requester_phone") or rdict.get("owner_phone"),
                        "name": rdict.get("full_name") or rdict.get("requester_name") or rdict.get("display_name"),
                    }
                    self._add_record(file_id, captured_at, sys_id, res_id, rec_type, idents, state, rdict, rdict)

            conn.close()
        except Exception:
            pass

    def _parse_log_or_txt(self, file_id, captured_at, origin, abs_path):
        try:
            with open(abs_path, encoding="utf-8") as f:
                lines = f.readlines()
        except Exception:
            return

        trace_data = defaultdict(dict)
        standalone_items = []

        for line in lines:
            line_str = line.strip()
            if not line_str:
                continue

            # Handover text format
            if line_str.startswith("-") and "|" in line_str:
                parts = [p.strip() for p in line_str.lstrip("-").split("|")]
                if len(parts) >= 6:
                    _ts, s_id, r_id, r_type, res, subj = parts[:6]
                    state = (
                        "ABSENT" if res == "NOT_FOUND"
                        else ("ACTIVE" if res == "ACTIVE"
                              else ("PRESENT_EXPOSED" if res == "IDENTIFIABLE" else "PRESENT"))
                    )
                    idents = {"subject": subj}
                    if "@" in subj:
                        idents["email"] = subj
                    elif subj.startswith("user_"):
                        idents["user_id"] = subj
                    self._add_record(file_id, captured_at, s_id, r_id, r_type, idents, state, line_str, line_str)
                continue

            # JSON-line log format
            json_idx = line_str.find("{")
            if json_idx != -1:
                try:
                    d = json.loads(line_str[json_idx:])
                    tr = d.get("trace_id") or d.get("requestId")
                    if tr:
                        trace_data[tr].update(d)
                        continue
                    standalone_items.append(d)
                    continue
                except (json.JSONDecodeError, ValueError):
                    pass

            # Trace ID extraction
            tr_match = re.search(r"\b((?:tr|rb)-[a-zA-Z0-9_\-]+)\b", line_str)
            tr = tr_match.group(1) if tr_match else None
            if not tr:
                tr_match2 = re.search(r"(?:requestId|trace_id)=([^\s]+)", line_str)
                if tr_match2:
                    tr = tr_match2.group(1).strip("\"'")

            entry_dict = {}
            srv_match = re.search(
                r"\b(account_service|search_service|support_platform|analytics_platform|"
                r"integration_service|backup_service|export_service|security_service|"
                r"identity_service|marketing_platform)\b",
                line_str,
            )
            if srv_match:
                entry_dict["service"] = srv_match.group(1)

            kvs = re.findall(r'(\w+)=(?:"([^"]*)"|(\S+))', line_str)
            for k, qv, uqv in kvs:
                raw_v = qv if qv != "" else uqv
                entry_dict[k] = raw_v.strip(' "\\\'')

            inner_kvs = re.findall(r'(\w+)=\\"([^\\"]*)\\"', line_str)
            for k, val in inner_kvs:
                entry_dict[k] = val.strip(' "\\\'')

            if tr:
                trace_data[tr].update(entry_dict)
            else:
                standalone_items.append(entry_dict)

        for _tr, data in trace_data.items():
            res_id = data.get("resource_id")
            sys_id = data.get("service") or data.get("system") or data.get("logger")
            subj = (
                data.get("lookup_key")
                or data.get("match_key")
                or data.get("subject_key")
                or data.get("subject_ref")
                or data.get("subject_reference")
                or data.get("correlation_key")
                or data.get("email")
                or data.get("user_id")
                or data.get("customer_email")
                or data.get("customer_reference")
            )

            if not res_id:
                continue

            if not sys_id or sys_id in ("readback_collector", "log_router"):
                if res_id.startswith("account_"):
                    sys_id = "account_service"
                elif res_id.startswith("search_"):
                    sys_id = "search_service"
                elif res_id.startswith("support_"):
                    sys_id = "support_platform"
                elif res_id.startswith("analytics_"):
                    sys_id = "analytics_platform"
                elif res_id.startswith("data_flow_"):
                    sys_id = "integration_service"
                elif res_id.startswith("backup_"):
                    sys_id = "backup_service"
                elif res_id.startswith("export_"):
                    sys_id = "export_service"
                elif res_id.startswith("audit_record_"):
                    sys_id = "security_service"
                elif res_id.startswith("tombstone_"):
                    sys_id = "identity_service"

            state = "PRESENT"
            if (
                data.get("http_status") == "404"
                or data.get("rows") == "0"
                or data.get("total_hits") == "0"
                or data.get("result") == "NOT_FOUND"
            ):
                state = "ABSENT"
            elif sys_id == "security_service":
                state = "PRESENT"
            elif sys_id == "analytics_platform":
                has_pii = bool(
                    (subj and ("@" in str(subj) or len(str(subj)) == 64))
                    or data.get("email")
                    or data.get("phone")
                    or data.get("email_hash")
                )
                state = "PRESENT_EXPOSED" if has_pii else "ANONYMIZED"
            elif sys_id == "support_platform":
                has_pii = bool(
                    (subj and "@" in str(subj))
                    or data.get("requester_email")
                    or data.get("requester_name")
                    or data.get("requester_phone")
                )
                state = "PRESENT_EXPOSED" if has_pii else "REDACTED"
            elif sys_id == "integration_service":
                en = data.get("enabled")
                state = "ACTIVE" if str(en).lower() in ("true", "1") else "DISABLED"
            elif sys_id == "backup_service":
                res_ok = data.get("restore_allowed")
                if res_ok is not None:
                    state = "ACTIVE" if str(res_ok).lower() in ("true", "1") else "BLOCKED"
                elif data.get("deletion_block") in ("false", "0", False) or data.get("eligible") in ("true", "1", True):
                    state = "ACTIVE"
                elif data.get("deletion_block") in ("true", "1", True) or data.get("eligible") in ("false", "0", False):
                    state = "BLOCKED"

            idents = {
                "user_id": data.get("subject_ref") or data.get("customer_reference") or (subj if subj and str(subj).startswith("user_") else None),
                "email": data.get("customer_email") or data.get("requester_email") or (subj if subj and "@" in str(subj) else None),
                "phone": data.get("phone") or data.get("requester_phone"),
                "name": data.get("requester_name") or data.get("display_name") or data.get("full_name"),
                "email_hash": data.get("email_hash") or (subj if subj and len(str(subj)) == 64 and " " not in str(subj) else None),
            }
            self._add_record(file_id, captured_at, sys_id, res_id, "LOG_ENTRY", idents, state, data, data)

        for data in standalone_items:
            res_id = data.get("resource_id")
            sys_id = data.get("system") or data.get("service")
            subj = data.get("subject_reference") or data.get("lookup_key") or data.get("email")

            if not res_id:
                continue

            state = "PRESENT"
            if data.get("result") == "NOT_FOUND" or data.get("http_status") == "404" or data.get("rows") == "0":
                state = "ABSENT"

            idents = {
                "user_id": subj if subj and str(subj).startswith("user_") else None,
                "email": subj if subj and "@" in str(subj) else None,
            }
            self._add_record(file_id, captured_at, sys_id, res_id, data.get("record_type", "LOG_ENTRY"), idents, state, data, data)

    def _parse_image_or_pdf(self, file_id, captured_at, origin, abs_path):
        """Load pre-extracted entries for PNG/PDF evidence when configured externally."""
        for art in self.media_artifacts.get(file_id, []):
            self._add_record(
                file_id,
                captured_at,
                art["system_id"],
                art["resource_id"],
                art["record_type"],
                art.get("identifiers", {}),
                art["state"],
                art.get("details", ""),
                art,
            )
