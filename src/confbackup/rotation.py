"""Правила хранения копий (ротация)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta

from .models import STATUS_FAILED, STATUS_OK, BackupRecord


def select_expired(
    backups: Iterable[BackupRecord],
    keep_last: int,
    max_age_days: int | None = None,
    now: datetime | None = None,
) -> list[BackupRecord]:
    """Копии одного источника, которые пора удалить.

    Хранятся не более ``keep_last`` свежих копий; при ``max_age_days`` удаляются
    и более старые. Никогда не удаляются самая свежая копия и самая свежая
    полная копия (status ok): иначе ошибки прав за ``keep_last`` запусков
    вытеснили бы последнюю копию, из которой можно восстановить всё.
    """
    now = now or datetime.now()
    candidates = sorted(
        (b for b in backups if b.status != STATUS_FAILED and b.deleted_at is None),
        key=lambda b: (b.created_at, b.id),
        reverse=True,
    )
    last_complete = next((b for b in candidates if b.status == STATUS_OK), None)
    expired = []
    for index, backup in enumerate(candidates):
        if index == 0 or backup is last_complete:
            continue
        too_many = index >= keep_last
        too_old = max_age_days is not None and now - backup.created_at > timedelta(
            days=max_age_days
        )
        if too_many or too_old:
            expired.append(backup)
    return expired
