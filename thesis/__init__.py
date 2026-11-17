"""thesis: deterministic Thesis Contract Core (v1: US equities, LONG only, 1D).

Domain objects (model), canonical serialization + SHA-256 (canonical), validation and integrity (validation),
outcome resolution (resolver), aggregate evaluation (evaluation), XNYS schedule helper (calendar), strict decoding
(serde) and the append-only JSONL journal (journal; import it as `thesis.journal`, the only module with file I/O).
No network, database, LLM or broker code. Nothing else in the repository imports this package.
"""

from thesis.calendar import xnys_schedule
from thesis.canonical import canonical_bytes, sha256_hex, thesis_sha256
from thesis.evaluation import evaluate
from thesis.model import (ADJUSTMENTS, RESOLVER_VERSION, SCHEMA_VERSION, AgentInfo, Bar, Direction, Evaluation,
                          Evidence, InputSnapshot, Outcome, OutcomeStatus, Prediction, Session, Thesis, ThesisRecord)
from thesis.resolver import ResolutionInputError, resolve
from thesis.validation import IntegrityError, ThesisValidationError, seal_thesis, validate_thesis, verify_record

__all__ = [
    "ADJUSTMENTS", "RESOLVER_VERSION", "SCHEMA_VERSION", "AgentInfo", "Bar", "Direction", "Evaluation", "Evidence",
    "InputSnapshot", "IntegrityError", "Outcome", "OutcomeStatus", "Prediction", "ResolutionInputError", "Session",
    "Thesis", "ThesisRecord", "ThesisValidationError", "canonical_bytes", "evaluate", "resolve", "seal_thesis",
    "sha256_hex", "thesis_sha256", "validate_thesis", "verify_record", "xnys_schedule",
]
