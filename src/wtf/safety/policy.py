"""What may be run, given a command's risk."""

from __future__ import annotations

from enum import Enum

from wtf.core.models import RiskLevel


class Decision(Enum):
    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"


def decide(risk: RiskLevel, *, assume_yes: bool) -> Decision:
    """`assume_yes` (--yes) only skips the question for read-only commands."""
    if risk is RiskLevel.READ_ONLY:
        return Decision.ALLOW if assume_yes else Decision.ASK
    if risk is RiskLevel.MODIFIES_FILES:
        return Decision.ASK
    return Decision.DENY
