"""Append-only JSON-lines log of ingestion failures.

A long batch run must not stop for one bad filing, but no failure may vanish
silently either. Each failure is one line, so the log can be read back,
counted by stage, and used to decide what to retry.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MAX_MESSAGE_CHARS = 500


class FailureLog:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def record(
        self,
        *,
        stage: str,
        ticker: str,
        error: BaseException,
        accession: str | None = None,
    ) -> None:
        entry = {
            "at": datetime.now(timezone.utc).isoformat(),
            "stage": stage,
            "ticker": ticker,
            "accession": accession,
            "error_type": type(error).__name__,
            "message": str(error)[:MAX_MESSAGE_CHARS],
        }

        self.path.parent.mkdir(parents=True, exist_ok=True)

        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(entry) + "\n")

    def read_all(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []

        with self.path.open(encoding="utf-8") as file:
            return [json.loads(line) for line in file if line.strip()]
