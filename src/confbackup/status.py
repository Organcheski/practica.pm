"""Состояние последних копий для мониторинга."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime

from .models import STATUS_FAILED, STATUS_PARTIAL, BackupRecord, SourceConfig

PROBLEM_STATES = frozenset({"partial", "failed", "corrupted", "missing", "stale", "no_backup"})


@dataclass(frozen=True)
class SourceStatus:
    source: str
    state: str  # ok, disabled или одно из PROBLEM_STATES
    backup_id: int | None = None
    created_at: datetime | None = None
    age_hours: float | None = None
    files_count: int = 0
    size_bytes: int = 0

    @property
    def is_problem(self) -> bool:
        return self.state in PROBLEM_STATES


def evaluate(
    source: SourceConfig, last: BackupRecord | None, now: datetime, stale_after_hours: int
) -> SourceStatus:
    """Состояние источника по последней копии."""
    if last is None:
        return SourceStatus(source.name, "no_backup" if source.enabled else "disabled")
    age = (now - last.created_at).total_seconds() / 3600
    if not source.enabled:
        state = "disabled"
    elif last.status == STATUS_FAILED:
        state = "failed"
    elif last.verify_status == "corrupted":
        state = "corrupted"
    elif last.verify_status == "missing" or (
        last.archive_path is not None and not last.archive_path.is_file()
    ):
        state = "missing"
    elif age > stale_after_hours:
        state = "stale"
    elif last.status == STATUS_PARTIAL:
        state = "partial"
    else:
        state = "ok"
    return SourceStatus(
        source.name, state, last.id, last.created_at, round(age, 1),
        last.files_count, last.size_bytes,
    )


def summary(statuses: list[SourceStatus], now: datetime) -> dict:
    """Словарь для вывода в JSON (Zabbix)."""
    problems = sum(status.is_problem for status in statuses)
    sources = []
    for status in statuses:
        item = asdict(status)
        if status.created_at:
            item["created_at"] = status.created_at.isoformat(timespec="seconds")
        sources.append(item)
    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "state": "problem" if problems else "ok",
        "problems": problems,
        "sources": sources,
    }
