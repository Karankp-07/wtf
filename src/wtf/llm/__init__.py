"""Optional diagnosis by a local model, for failures no rule recognises."""

from wtf.llm.diagnosis import ModelClient, diagnose_with_model
from wtf.llm.ollama import OllamaClient, is_loopback_url

__all__ = ["ModelClient", "OllamaClient", "diagnose_with_model", "is_loopback_url"]
