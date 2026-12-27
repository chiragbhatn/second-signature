"""Settings, every one of which an environment variable can override.

`submission.yaml` passes them in its `env:` block. That is how the parts are
switched off one at a time for the comparisons in the Writeup.

| Variable                | Default | Meaning                                       |
|-------------------------|---------|-----------------------------------------------|
| HARNESS_SURVEY          | 1       | have the documents read before work starts    |
| HARNESS_SECOND_OPINION  | 1       | have the task worked out twice, independently  |
| HARNESS_DOCUMENTS       | 1       | offer read_document                           |
| HARNESS_VISION          | 1       | offer view, on models that accept images      |
| HARNESS_LEDGER          | 1       | offer the requirement ledger                  |
| HARNESS_NOTES           | 1       | have old texts replaced by the model's notes  |
| HARNESS_GATE_ROUNDS     | 3       | times the file checks may send work back      |
| HARNESS_REVIEW_ROUNDS   | 3       | times the reviewer may send work back         |
| HARNESS_SWEEP           | 1       | compare a register with the documents again   |
| HARNESS_TOKEN_BUDGET    | 90M     | tokens for the whole task, cached ones too    |
| HARNESS_COST_BUDGET     | (none)  | the same in money, as tokens of new input     |
| HARNESS_SURVEY_EFFORT   | medium  | reasoning effort of the readers               |
| HARNESS_REVIEW_EFFORT   | (same)  | reasoning effort of the second opinion/review |
| REASONING_EFFORT        | (model) | reasoning effort of the engineer              |
| MAX_OUTPUT_TOKENS       | (model) | output limit of one model call                |
| COMPACT_AT_TOKENS       | 150000  | length at which a conversation is shortened   |
| HARNESS_TRACE           | 0       | log every role's full report, for development |

Import this module before `base_agent`, which reads its own settings from the
environment when it is imported.
"""

from __future__ import annotations

import os

MODEL = os.environ.get("MODEL_NAME", "")
TEXT_ONLY_MODELS = ("gpt-oss", "glm-5.2")  # of the models an entry may declare

# The base agent asks for 32,000 output tokens. These models give twice that
# (docs/models.md), and their reasoning counts against it.
if any(name in MODEL.lower() for name in ("gemini-4", "gemini-helium")):
  os.environ.setdefault("MAX_OUTPUT_TOKENS", "65536")


def _on(name: str, default: str = "1") -> bool:
  return os.environ.get(name, default).strip().lower() not in ("0", "false", "off", "no", "")


def _number(name: str, default: int) -> int:
  return int(os.environ.get(name) or default)


SURVEY = _on("HARNESS_SURVEY")
SECOND_OPINION = _on("HARNESS_SECOND_OPINION")
DOCUMENTS = _on("HARNESS_DOCUMENTS")
VISION = _on("HARNESS_VISION") and not any(m in MODEL.lower() for m in TEXT_ONLY_MODELS)
LEDGER = _on("HARNESS_LEDGER")
NOTES = _on("HARNESS_NOTES")
GATE_ROUNDS = _number("HARNESS_GATE_ROUNDS", 3)
REVIEW_ROUNDS = _number("HARNESS_REVIEW_ROUNDS", 3)
SWEEP = _on("HARNESS_SWEEP")
TRACE = _on("HARNESS_TRACE", "0")
SURVEY_EFFORT = os.environ.get("HARNESS_SURVEY_EFFORT", "medium")
REVIEW_EFFORT = os.environ.get("HARNESS_REVIEW_EFFORT", "")

# The evaluator stops a task at 100M tokens, cached ones included. Each step
# ends once the whole task has used this share of our own, lower limit.
TOKEN_BUDGET = _number("HARNESS_TOKEN_BUDGET", 90_000_000)
# A second limit on what the task costs, in tokens of new input: divide the money
# by the price of one. 0 is no limit.
COST_BUDGET = _number("HARNESS_COST_BUDGET", 0)
SURVEY_SHARE, SECOND_SHARE, WORK_SHARE, REVIEW_SHARE = 0.10, 0.25, 0.65, 0.85

# Notes and file index stay in every prompt. Their sizes suit conversations that
# are shortened at 150,000 tokens, and shrink with a lower limit.
COMPACT_AT = _number("COMPACT_AT_TOKENS", 150_000)
ROOM = min(1.0, COMPACT_AT / 150_000)


def summary() -> str:
  """Describes the settings in force, for the log."""
  return (
      f"model {MODEL}, survey {SURVEY}, second opinion {SECOND_OPINION}, documents {DOCUMENTS}, vision {VISION},"
      f" ledger {LEDGER}, notes {NOTES}, gate {GATE_ROUNDS}, review {REVIEW_ROUNDS}, sweep {SWEEP}, token budget {TOKEN_BUDGET}, cost budget {COST_BUDGET or 'none'}, shortened at {COMPACT_AT}"
  )
