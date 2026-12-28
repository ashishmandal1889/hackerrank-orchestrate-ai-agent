"""
Identity Resolver: Resolves current and historical customer identifiers
from user_identities.csv and user_audit_log.csv.
"""

import csv
import os
from collections import defaultdict


class IdentityResolver:
    def __init__(self, dataset_dir):
        self.dataset_dir = dataset_dir
        self.users_by_email = {}
        self.users_by_id = {}
        self.users_by_hash = {}
        self.users_by_phone = {}

        self.historical_to_uid = defaultdict(list)
        self.user_hashes = defaultdict(set)
        self.user_emails = defaultdict(set)
        self.user_phones = defaultdict(set)
        self.user_names = defaultdict(set)

        self._load_identities()
        self._load_audit_log()

    def _load_identities(self):
        path = os.path.join(self.dataset_dir, "user_identities.csv")
        if not os.path.exists(path):
            return
        with open(path, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                uid = r["user_id"]
                email = (r.get("email") or "").lower().strip()
                phone = (r.get("phone") or "").strip()
                name = (r.get("name") or "").strip()
                ehash = (r.get("email_hash") or "").lower().strip()

                self.users_by_id[uid] = r
                if email:
                    self.users_by_email[email] = r
                    self.user_emails[uid].add(email)
                if ehash:
                    self.users_by_hash[ehash] = uid
                    self.user_hashes[uid].add(ehash)
                if phone:
                    self.users_by_phone[phone] = uid
                    self.user_phones[uid].add(phone)
                if name:
                    self.user_names[uid].add(name)

    def _load_audit_log(self):
        path = os.path.join(self.dataset_dir, "user_audit_log.csv")
        if not os.path.exists(path):
            return
        with open(path, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                uid = r.get("user_id")
                fn = r.get("field_name")
                old_v = (r.get("old_value") or "").strip()
                new_v = (r.get("new_value") or "").strip()

                if fn in ("email", "email_hash", "phone", "name"):
                    if old_v:
                        self.historical_to_uid[old_v.lower()].append(uid)
                    if new_v:
                        self.historical_to_uid[new_v.lower()].append(uid)

                    if fn == "email":
                        if old_v:
                            self.user_emails[uid].add(old_v.lower())
                        if new_v:
                            self.user_emails[uid].add(new_v.lower())
                    elif fn == "email_hash":
                        if old_v:
                            self.user_hashes[uid].add(old_v.lower())
                        if new_v:
                            self.user_hashes[uid].add(new_v.lower())
                    elif fn == "phone":
                        if old_v:
                            self.user_phones[uid].add(old_v)
                        if new_v:
                            self.user_phones[uid].add(new_v)
                    elif fn == "name":
                        if old_v:
                            self.user_names[uid].add(old_v)
                        if new_v:
                            self.user_names[uid].add(new_v)

    def resolve(self, email):
        clean = email.lower().strip()
        uid = None
        if clean in self.users_by_email:
            uid = self.users_by_email[clean]["user_id"]
        elif clean in self.historical_to_uid:
            uid = self.historical_to_uid[clean][0]

        if not uid:
            return None

        u = self.users_by_id.get(uid, {})
        return {
            "user_id": uid,
            "primary_email": u.get("email", clean),
            "query_email": clean,
            "name": u.get("name", ""),
            "phone": u.get("phone", ""),
            "emails": list(self.user_emails.get(uid, [clean])),
            "email_hashes": list(self.user_hashes.get(uid, [])),
            "phones": list(self.user_phones.get(uid, [])),
            "names": list(self.user_names.get(uid, [])),
        }
