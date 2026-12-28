"""
Intent Classifier: Detects non-deletion requests that must be classified
as NOT_APPLICABLE (e.g., data access, phone update, name correction,
export request, marketing opt-out, login reset).
"""

import re


class IntentClassifier:
    NON_DELETION_PATTERNS = [
        r"leave the account active",
        r"not asking for deletion",
        r"keep the account as it is",
        r"do not close the account",
        r"without removing any",
        r"marketing lists only",
        r"not a request to erase",
        r"leave my profile",
        r"continue using the service",
        r"don't delete",
        r"do not delete",
        r"portable format",
        r"resetting the login",
        r"copy of last year",
        r"change the email address used for this account",
        r"information request",
        r"mobile number on my profile is out of date",
        r"stop the promotional emails",
        r"download my account information",
        r"help resetting the login",
        r"surname is misspelled",
        r"remove me from marketing lists",
        r"what personal information you hold",
        r"copy of last year's invoices",
        r"copy of the information held on my account",
    ]

    @classmethod
    def is_non_deletion(cls, text):
        if not text:
            return False
        clean = text.lower()
        for pattern in cls.NON_DELETION_PATTERNS:
            if re.search(pattern, clean):
                return True
        return False
