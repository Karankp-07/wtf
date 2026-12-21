"""Diagnosis: deterministic rules first; a local model later handles the rest."""

from wtf.diagnosis.engine import diagnose
from wtf.diagnosis.rules import Rule, RuleSet, load_builtin_rules, load_rules

__all__ = ["Rule", "RuleSet", "diagnose", "load_builtin_rules", "load_rules"]
