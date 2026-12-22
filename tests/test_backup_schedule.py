"""Automatic local copies with simulated dates and a real private filesystem."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call
from uuid import uuid4

import pytest

from backend.app.backup import schedule
from backend.app.backup.bundle import BackupError
from backend.app.backup.retained import Profile

DAY = schedule.DAY
START = 20000 * DAY + 3600


@pytest.fixture
def profile():
    with TemporaryDirectory(dir="/tmp") as name:
        current = Profile(Path(name))
        current.prepare(initialize=True)
        yield current


def make(profile):
    folder = profile.copies / ("backup-" + uuid4().hex)
    folder.mkdir(mode=0o700)
    return folder


def succeed(profile, name):
    profile.lookup(name)
    return 3


def run(profile, now=START, create=make, verify=succeed):
    with schedule.exclusive(profile):
        return schedule.daily(profile, create, verify, now=now)


def days(profile, count):
    for i in range(count):
        run(profile, START + i * DAY)
    return START + (count - 1) * DAY


def test_second_run_verifies_same_copy(profile):
    create = Mock(side_effect=make)
    verify = Mock(side_effect=succeed)
    run(profile, create=create, verify=verify)
    run(profile, START + 60, create=create, verify=verify)
    (only,) = profile.entries()
    create.assert_called_once_with(profile)
    assert verify.call_args_list == [call(profile, only.name)] * 2


def test_midnight_utc(profile):
    run(profile, START - 3601)
    run(profile, START - 3600)
    assert len(list(profile.entries())) == 2


def test_no_backfill_or_manual_adoption(profile):
    manual = make(profile)
    run(profile)
    run(profile, START + 100 * DAY)
    assert len(list(profile.entries())) == 3
    assert manual.name not in {
        r.name for r in schedule.history(profile, START + 100 * DAY)
    }


def test_create_failure_does_not_count(profile):
    with pytest.raises(OSError):
        run(profile, create=Mock(side_effect=OSError))
    assert schedule.history(profile, START) == []
    run(profile)
    assert len(list(profile.entries())) == 1


@pytest.mark.parametrize("existing", [False, True])
def test_failed_verification_remains_pending_until_retry(profile, existing):
    if existing:
        run(profile)
    with pytest.raises(BackupError):
        run(profile, verify=Mock(side_effect=BackupError))
    (record,) = schedule.history(profile, START)
    assert not record.verified
    with pytest.raises(BackupError):
        schedule.review(profile, succeed, now=START)
    run(profile)
    (final,) = schedule.history(profile, START)
    assert final.verified and final.name == record.name
    assert len(list(profile.entries())) == 1


def test_no_new_copy_if_today_missing(profile):
    run(profile)
    (only,) = profile.entries()
    only.rmdir()
    with pytest.raises(FileNotFoundError):
        run(profile)
    assert not list(profile.entries())


def test_prior_pending_copy_never_suggested(profile):
    with pytest.raises(BackupError):
        run(profile, START - DAY, verify=Mock(side_effect=BackupError))
    now = days(profile, 7)
    assert schedule.review(profile, succeed, now=now) == []


def test_no_review_before_daily(profile):
    with pytest.raises(BackupError):
        schedule.review(profile, succeed, now=START)


def test_no_review_with_stale_verification(profile):
    now = days(profile, 8)
    with pytest.raises(BackupError):
        schedule.review(profile, succeed, now=now + DAY)


def test_protect_latest_seven(profile):
    assert schedule.review(profile, succeed, now=days(profile, 7)) == []


def test_require_seven_full_days(profile):
    run(profile, START + 1)
    for i in range(1, 8):
        run(profile, START + i * DAY)
    now = START + 7 * DAY
    assert schedule.review(profile, succeed, now=now) == []
    assert len(schedule.review(profile, succeed, now=now + 1)) == 1


def test_review_does_not_delete_or_follow_mtime(profile):
    manual = make(profile)
    now = days(profile, 9)
    before = set(profile.entries())
    rows = schedule.history(profile, now)
    os.utime(profile.lookup(rows[0].name), (1, 1))
    verify = Mock(side_effect=succeed)
    result = schedule.review(profile, verify, now=now)
    assert result == rows[7:]
    assert verify.call_args_list == [call(profile, item.name) for item in rows[:7]]
    assert manual in before and set(profile.entries()) == before


def test_failed_keeper_stops_review(profile):
    now = days(profile, 8)
    with pytest.raises(BackupError):
        schedule.review(profile, Mock(side_effect=[1, BackupError]), now=now)
    assert len(list(profile.entries())) == 8


def test_lock_rejects_overlap_and_releases_after_error(profile):
    with pytest.raises(BackupError), schedule.exclusive(profile):
        run(profile)
    run(profile)


def test_no_disk_space_blocks_create(profile, monkeypatch):
    create = Mock()
    monkeypatch.setattr(schedule, "require_space", Mock(side_effect=BackupError))
    with pytest.raises(BackupError):
        run(profile, create=create)
    create.assert_not_called()


def test_clock_reversal(profile):
    run(profile)
    with pytest.raises(BackupError):
        run(profile, START - 1)


@pytest.mark.parametrize("change", ["contents", "date", "permissions", "key", "link"])
def test_invalid_receipt_stops_schedule(profile, change):
    run(profile)
    (receipt,) = (profile.copies / ".daily").iterdir()
    if change == "contents":
        receipt.write_bytes(b"invalid")
    elif change == "date":
        receipt.rename(receipt.parent / "2000-01-01")
    elif change == "permissions":
        receipt.chmod(0o644)
    elif change == "key":
        profile.key.write_bytes(os.urandom(32))
    else:
        copy = receipt.rename(profile.home / "old")
        receipt.symlink_to(copy)
    with pytest.raises((BackupError, OSError)):
        run(profile)
    assert len(list(profile.entries())) == 1


def test_watch_polls_without_duplicate_runs():
    tick = Mock(return_value="OK")
    clock = Mock(side_effect=[START, START + 10, START + DAY, KeyboardInterrupt])
    with pytest.raises(KeyboardInterrupt):
        schedule.watch(tick, clock=clock, sleep=Mock())
    assert tick.call_count == 2


def test_watch_retries_database_outage():
    tick = Mock(side_effect=[ConnectionError, "OK"])
    sleep = Mock()
    with pytest.raises(KeyboardInterrupt):
        schedule.watch(
            tick,
            retry=(ConnectionError,),
            clock=Mock(side_effect=[START, START + 900, KeyboardInterrupt]),
            sleep=sleep,
        )
    assert tick.call_count == 2
    assert sleep.call_args_list == [call(900), call(60)]


def test_watch_stops_on_integrity_failure():
    with pytest.raises(BackupError):
        schedule.watch(
            Mock(side_effect=BackupError), retry=(ConnectionError,), sleep=Mock()
        )


def test_watch_rejects_clock_reversal():
    with pytest.raises(BackupError):
        schedule.watch(
            Mock(return_value="OK"),
            clock=Mock(side_effect=[START, START - DAY]),
            sleep=Mock(),
        )
