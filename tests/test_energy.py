# SPDX-FileCopyrightText: 2026 gurrier <https://github.com/gurrier>
# SPDX-License-Identifier: GPL-3.0-only
"""Counting records once, and on the right day."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from custom_components.powerpal_direct.energy import CLOCK_RESET_THRESHOLD_S, EnergyAccumulator, EnergyState
from custom_components.powerpal_direct.protocol import Measurement

TZ = ZoneInfo("Australia/Melbourne")


def ts(*args: int) -> int:
    return int(datetime(*args, tzinfo=TZ).timestamp())


def test_counts_each_record_once() -> None:
    acc = EnergyAccumulator(EnergyState(), TZ)
    first = acc.add(Measurement(ts(2026, 10, 14, 12, 0), 5))
    assert first is not None and first.interval_s is None
    second = acc.add(Measurement(ts(2026, 10, 14, 12, 1), 7))
    assert second is not None and second.interval_s == 60
    # A replay of either, as history overlapping what was already counted.
    assert acc.add(Measurement(ts(2026, 10, 14, 12, 0), 5)) is None
    assert acc.add(Measurement(ts(2026, 10, 14, 12, 1), 7)) is None
    assert acc.state.total_pulses == 12
    assert acc.state.daily_pulses == 12
    assert acc.watermark == ts(2026, 10, 14, 12, 1)


def test_replayed_records_book_to_their_own_day() -> None:
    state = EnergyState(total_pulses=100, daily_pulses=40, daily_date="2026-10-14", watermark=ts(2026, 10, 14, 23, 50))
    acc = EnergyAccumulator(state, TZ)
    # Catch-up after midnight: the first records are still yesterday's.
    acc.add(Measurement(ts(2026, 10, 14, 23, 59), 3))
    assert (state.daily_date, state.daily_pulses) == ("2026-10-14", 43)
    acc.add(Measurement(ts(2026, 10, 15, 0, 0), 2))
    assert (state.daily_date, state.daily_pulses) == ("2026-10-15", 2)
    assert state.total_pulses == 105


def test_late_record_from_a_finished_day_only_adds_to_total() -> None:
    # The midnight timer already started today; a record from yesterday then turns up.
    state = EnergyState(total_pulses=10, daily_pulses=0, daily_date="2026-10-15", watermark=ts(2026, 10, 14, 23, 58))
    acc = EnergyAccumulator(state, TZ)
    acc.add(Measurement(ts(2026, 10, 14, 23, 59), 4))
    assert state.total_pulses == 14
    assert (state.daily_date, state.daily_pulses) == ("2026-10-15", 0)


def test_roll_day_only_moves_forward() -> None:
    state = EnergyState(daily_pulses=9, daily_date="2026-10-15")
    acc = EnergyAccumulator(state, TZ)
    assert not acc.roll_day(date(2026, 10, 14))
    assert not acc.roll_day(date(2026, 10, 15))
    assert state.daily_pulses == 9
    assert acc.roll_day(date(2026, 10, 16))
    assert (state.daily_date, state.daily_pulses) == ("2026-10-16", 0)


def test_clock_set_far_back_resumes_counting() -> None:
    watermark = ts(2026, 10, 14, 12, 0)
    state = EnergyState(total_pulses=10, daily_date="2026-10-14", watermark=watermark)
    acc = EnergyAccumulator(state, TZ)
    reset_to = watermark - CLOCK_RESET_THRESHOLD_S - 60
    result = acc.add(Measurement(reset_to, 3))
    assert result is not None and result.clock_reset
    assert state.total_pulses == 13
    assert acc.watermark == reset_to


def test_state_round_trips() -> None:
    state = EnergyState(total_pulses=1, daily_pulses=2, daily_date="2026-10-14", watermark=3)
    assert EnergyState.from_dict(state.as_dict()) == state
    assert EnergyState.from_dict(None) == EnergyState()


def test_a_saved_zero_watermark_means_none() -> None:
    assert EnergyState.from_dict({"total_pulses": 0, "watermark": 0}).watermark is None


def test_records_re_stamped_by_a_clock_nudge_are_not_counted_twice() -> None:
    # As seen on a real Powerpal: while released, something nudged its clock forward a
    # second, twice, and the replay included already-counted minutes re-stamped.
    base = ts(2026, 10, 16, 12, 33)
    acc = EnergyAccumulator(EnergyState(watermark=base, total_pulses=73), TZ)
    replayed = [
        (base + 1, 17),  # 12:33:00 again, re-stamped
        (base + 61, 16),
        (base + 121, 15),
        (base + 181, 14),
        (base + 182, 14),  # 12:36:01 again, re-stamped
    ]
    counted = [acc.add(Measurement(t, p)) for t, p in replayed]
    assert [c is not None for c in counted] == [False, True, True, True, False]
    assert acc.state.total_pulses == 73 + 16 + 15 + 14
    assert acc.watermark == base + 182
    # The next real minute, on the shifted grid, still counts, a minute after.
    assert acc.add(Measurement(base + 242, 13)) is not None


def test_watermark_moves_with_a_clock_correction_so_nothing_is_lost() -> None:
    # The Powerpal's clock was 120 s ahead; after it's set back, its next readings carry
    # timestamps 120 s earlier than before. Without moving the watermark they'd all look
    # already counted until the clock caught up again.
    base = ts(2026, 10, 16, 12, 0)
    acc = EnergyAccumulator(EnergyState(watermark=base, total_pulses=10), TZ)
    acc.shift_watermark(-120)
    assert acc.watermark == base - 120
    result = acc.add(Measurement(base - 60, 7))  # the next minute, on the corrected clock
    assert result is not None and result.interval_s == 60
    assert acc.state.total_pulses == 17


def test_shift_watermark_with_nothing_counted_yet() -> None:
    acc = EnergyAccumulator(EnergyState(), TZ)
    acc.shift_watermark(60)
    assert acc.watermark is None


def test_records_book_to_their_own_half_hour() -> None:
    acc = EnergyAccumulator(EnergyState(), TZ)
    acc.add(Measurement(ts(2026, 10, 14, 12, 28), 5))
    acc.add(Measurement(ts(2026, 10, 14, 12, 29), 7))
    state = acc.state
    assert state.interval_start == ts(2026, 10, 14, 12, 0)
    assert state.interval_pulses == 12
    assert state.last_interval_pulses == 0  # nothing known about the one before

    acc.add(Measurement(ts(2026, 10, 14, 12, 30), 3))
    assert state.interval_start == ts(2026, 10, 14, 12, 30)
    assert state.interval_pulses == 3
    assert (state.last_interval_start, state.last_interval_pulses) == (ts(2026, 10, 14, 12, 0), 12)


def test_the_boundary_minute_arriving_after_the_clock_rolled_lands_in_its_own_half_hour() -> None:
    acc = EnergyAccumulator(EnergyState(), TZ)
    acc.add(Measurement(ts(2026, 10, 14, 12, 28), 5))
    # The clock reaches 12:30:00 before the 12:29 record arrives (it comes at 12:30:13).
    assert acc.roll_interval(ts(2026, 10, 14, 12, 30)) is True
    assert acc.roll_interval(ts(2026, 10, 14, 12, 30)) is False
    assert acc.state.interval_pulses == 0
    acc.add(Measurement(ts(2026, 10, 14, 12, 29), 7))
    assert acc.state.interval_pulses == 0
    assert (acc.state.last_interval_start, acc.state.last_interval_pulses) == (ts(2026, 10, 14, 12, 0), 12)
    assert acc.state.total_pulses == 12


def test_catch_up_fills_the_previous_half_hour_but_not_older_ones() -> None:
    acc = EnergyAccumulator(EnergyState(watermark=ts(2026, 10, 14, 11, 40)), TZ)
    # The clock rolled twice with nothing arriving: an outage from 11:40 to 12:35.
    acc.roll_interval(ts(2026, 10, 14, 12, 0))
    acc.roll_interval(ts(2026, 10, 14, 12, 30))
    assert (acc.state.last_interval_start, acc.state.last_interval_pulses) == (ts(2026, 10, 14, 12, 0), 0)
    for minute in range(41, 60):
        acc.add(Measurement(ts(2026, 10, 14, 11, minute), 1))
    for minute in range(0, 30):
        acc.add(Measurement(ts(2026, 10, 14, 12, minute), 2))
    for minute in range(30, 35):
        acc.add(Measurement(ts(2026, 10, 14, 12, minute), 3))
    assert acc.state.total_pulses == 19 + 60 + 15
    assert acc.state.last_interval_pulses == 60
    assert acc.state.interval_pulses == 15


def test_half_hour_state_round_trips() -> None:
    state = EnergyState(
        total_pulses=1,
        watermark=2,
        interval_start=1800,
        interval_pulses=3,
        last_interval_start=0,
        last_interval_pulses=4,
    )
    assert EnergyState.from_dict(state.as_dict()) == state
    # Saved by a version without the half-hour fields.
    old = EnergyState.from_dict({"total_pulses": 1, "daily_pulses": 0, "daily_date": None, "watermark": 2})
    assert (old.interval_start, old.interval_pulses, old.last_interval_pulses) == (None, 0, None)
