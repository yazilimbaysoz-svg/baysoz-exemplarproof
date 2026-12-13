"""Project metadata for baysoz-exemplarproof.

Baysöz Labs <baysozlabs@proton.me>
"""

from __future__ import annotations

__version__ = "1.0.0"
PROJECT_NAME = "baysoz-exemplarproof"
VENDOR = "Baysöz Labs"
VENDOR_EMAIL = "baysozlabs@proton.me"
PROJECT_URL = "https://github.com/yazilimbaysoz-svg/baysoz-exemplarproof"
REPORT_SCHEMA = "baysoz-exemplarproof/report/v1"
SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
SARIF_VERSION = "2.1.0"


def attribution() -> str:
    """Return the canonical vendor attribution string."""

    return f"{VENDOR} <{VENDOR_EMAIL}>"


def version_line() -> str:
    """Return the CLI version banner with explicit attribution."""

    return f"{PROJECT_NAME} {__version__} — {attribution()}"
