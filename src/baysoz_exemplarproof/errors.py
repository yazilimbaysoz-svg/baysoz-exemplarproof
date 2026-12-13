"""Typed errors for baysoz-exemplarproof.

Baysöz Labs <baysozlabs@proton.me>
"""

from __future__ import annotations


class ExemplarProofError(Exception):
    """Base class for all expected, user-facing errors."""


class InputError(ExemplarProofError):
    """Raised when an input document cannot be read or parsed."""


class ConfigError(ExemplarProofError):
    """Raised when a policy configuration is invalid."""
