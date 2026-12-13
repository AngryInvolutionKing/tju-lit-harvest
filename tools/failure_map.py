"""Failure taxonomy shared by the batch runner and the docs.

Based on PaperSearch's `infrastructure/runlog/failureClass.ts`, with a
separate timeout class. A missing PDF, timeout, or generic error does not
establish that access was denied.

Usage:
    from failure_map import classify, label, tag, counts_by_class
"""

NO_ACCESS = "no_access"
USER_SIDE = "user_side"
EXTERNAL = "external"
UNSUPPORTED = "unsupported"
UNEXPLAINED = "unexplained"
TIMEOUT = "timeout"

CLASSES = (NO_ACCESS, USER_SIDE, EXTERNAL, UNSUPPORTED, UNEXPLAINED, TIMEOUT)

LABELS = {
    NO_ACCESS: "没权限",
    USER_SIDE: "要你处理",
    EXTERNAL: "外部原因",
    UNSUPPORTED: "待适配",
    UNEXPLAINED: "原因不明",
    TIMEOUT: "等待超时",
}

PAPERSEARCH_TIMEOUT_CODES = frozenset({
    "browser-operation-timeout",
    "download-timeout",
    "page-not-saved",
})

# code -> class. Codes are what pw_harvest.py and the gate print.
# Keys are lowercase hyphenated; classify() normalises `_` to `-` so both
# `egress_blocked` and `egress-blocked` land on the same class.
CODE_CLASS = {
    # entitlement really denied by the publisher
    "subscription-unavailable": NO_ACCESS,
    "entitlement-missing": NO_ACCESS,
    "institution-pdf-entitlement-missing": NO_ACCESS,
    "no-access": NO_ACCESS,
    "institution-federation-unavailable": NO_ACCESS,
    # needs a human in the loop
    "captcha": USER_SIDE,
    "captcha-required": USER_SIDE,
    "challenge-required": USER_SIDE,
    "needs-login": USER_SIDE,
    "login-not-reached": USER_SIDE,
    # the environment or the publisher is at fault
    "egress-not-campus": EXTERNAL,
    "egress-blocked": EXTERNAL,
    "egress-blocked-cloudflare": EXTERNAL,
    "cloudflare": EXTERNAL,
    "cf-challenge": EXTERNAL,
    "publisher-unreachable": EXTERNAL,
    # the page works but we cannot turn it into bytes yet
    "no-pdf-entry": UNSUPPORTED,
    "no-pdf-link": UNSUPPORTED,
    "no-url": UNSUPPORTED,
    "viewer-only": UNSUPPORTED,
    "http-404": UNSUPPORTED,
    # waiting or completing the download exceeded the usable window
    "timeout": TIMEOUT,
    **dict.fromkeys(PAPERSEARCH_TIMEOUT_CODES, TIMEOUT),
    # everything else stays unexplained until proven otherwise
    "fetch-error": UNEXPLAINED,
    "http-403": UNEXPLAINED,
    "no-bytes": UNEXPLAINED,
    "landing-blocked": UNEXPLAINED,
}


def _norm(code):
    return str(code).strip().lower().replace("_", "-")


def classify(code):
    """Map a failure code to its reporting class."""
    if not code:
        return UNEXPLAINED
    return CODE_CLASS.get(_norm(code), UNEXPLAINED)


def label(cls):
    return LABELS.get(cls, LABELS[UNEXPLAINED])


def tag(cls):
    return "<%s>" % CLASSES.index(cls) if cls in CLASSES else "<%s>" % len(CLASSES)


def counts_by_class(items):
    out = {c: 0 for c in CLASSES}
    for it in items:
        if it.get("status") == "ok":
            continue
        out[classify(it.get("code") or it.get("status"))] += 1
    return {k: v for k, v in out.items() if v}
