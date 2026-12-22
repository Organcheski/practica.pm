from datetime import datetime, timedelta

import pytest

from confbackup.models import BackupRecord
from confbackup.rotation import select_expired

NOW = datetime(2026, 12, 17, 12, 0)


def backup(number: int, days_ago: float, status: str = "ok", deleted: bool = False):
    return BackupRecord(
        number, "app", NOW - timedelta(days=days_ago), status,
        deleted_at=NOW if deleted else None,
    )


def ids(backups):
    return sorted(b.id for b in backups)


@pytest.mark.parametrize(("keep", "expired"), [(1, [1, 2, 3]), (3, [1]), (4, []), (10, [])])
def test_keep_last_boundaries(keep, expired):
    backups = [backup(n, days_ago=5 - n) for n in (1, 2, 3, 4)]
    assert ids(select_expired(backups, keep, now=NOW)) == expired


def test_empty_list():
    assert select_expired([], 1, now=NOW) == []


def test_failed_and_deleted_do_not_count():
    backups = [backup(1, 4), backup(2, 3, "failed"), backup(3, 2, deleted=True), backup(4, 1)]
    assert select_expired(backups, 2, now=NOW) == []


def test_last_complete_copy_survives_a_series_of_partial_ones():
    backups = [backup(1, 5), backup(2, 4)] + [backup(n, 6 - n, "partial") for n in (3, 4, 5)]
    assert ids(select_expired(backups, 2, now=NOW)) == [1, 3]


def test_max_age_boundary():
    backups = [backup(1, 30.01), backup(2, 30), backup(3, 1)]
    assert ids(select_expired(backups, 10, max_age_days=30, now=NOW)) == [1]


def test_newest_copy_is_never_removed_even_if_old():
    backups = [backup(1, 400), backup(2, 300)]
    assert ids(select_expired(backups, 5, max_age_days=30, now=NOW)) == [1]
