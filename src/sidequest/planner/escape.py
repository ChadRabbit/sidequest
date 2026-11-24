"""2-fail escape hatch state transitions after grading an attempt."""

from __future__ import annotations

from typing import Literal

from ..models import Block


def after_attempt(block: Block, passed: bool) -> Block:
    """Update block status, attempt counter, and escape_stage after a graded attempt."""
    if passed:
        return block.model_copy(update={"status": "passed"})

    attempts = block.attempts + 1
    escape_stage: Literal[0, 1, 2]
    if attempts >= 3:
        escape_stage = 2
    elif attempts >= 2:
        escape_stage = 1
    else:
        escape_stage = 0

    return block.model_copy(
        update={
            "attempts": attempts,
            "status": "in_progress",
            "escape_stage": escape_stage,
        }
    )
