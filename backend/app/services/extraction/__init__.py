"""Extraction pipeline: prompt -> LLM (or heuristic) -> validated payload -> apply.

Public entry points:

* :func:`app.services.extraction.llm_extractor.extract_message` -- message to
  :class:`ExtractionOutcome` (never raises; falls back to the deterministic
  heuristic extractor).
* :func:`app.services.extraction.apply.apply_extraction` -- outcome to database
  rows, with dedupe / integrity / matching and the review queue.
"""

from __future__ import annotations

from app.services.extraction.apply import ApplyOutcome, apply_extraction
from app.services.extraction.heuristic import heuristic_extract
from app.services.extraction.llm_extractor import ExtractionOutcome, extract_message
from app.services.extraction.prompts import PROMPT_VERSION

__all__ = [
    "ApplyOutcome",
    "ExtractionOutcome",
    "PROMPT_VERSION",
    "apply_extraction",
    "extract_message",
    "heuristic_extract",
]
