# SPDX-FileCopyrightText: 2026 gurrier <https://github.com/gurrier>
# SPDX-License-Identifier: GPL-3.0-only
"""Turning Powerpal records into energy totals, without counting any minute twice.

Pure Python, no Home Assistant, so it can be tested on its own.

Every record the Powerpal sends, live or replayed from its history, covers one minute
and carries its own timestamp. A persisted watermark (the newest timestamp already
counted) is what makes replaying history safe: anything at or below it has been
counted, so catch-up can simply ask for everything after it.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime, tzinfo
from typing import Any

from .protocol import Measurement

# A record this far behind the watermark can't be a resend of one already counted: the
# Powerpal's clock has been set back (e.g. reset by a battery change). Counting resumes
# from the new clock, rather than ignoring every record until it catches up again.
CLOCK_RESET_THRESHOLD_S = 24 * 3600

# Real records are a minute apart. One that follows the last counted record more closely
# than this is that same minute, re-stamped: while nothing is connected the Powerpal's
# clock gains about a second a minute, and it re-stamps its stored records when it
# re-aligns on reconnecting (seen on a real one: 12:33:00 came back as 12:33:01).
MIN_RECORD_SPACING_S = 30

# Demand tariffs bill the highest half-hour average, so energy is also booked by the
# half hour each record's own timestamp falls in. Half hours start on the clock, which
# is the same instant in every time zone whose offset is a whole or half hour.
INTERVAL_S = 1800


def interval_start_of(timestamp: int) -> int:
    """The start of the half hour a timestamp falls in."""
    return timestamp - timestamp % INTERVAL_S


@dataclass(slots=True)
class EnergyState:
    """What has to survive a restart."""

    total_pulses: int = 0
    daily_pulses: int = 0
    # The local date daily_pulses belongs to, ISO format.
    daily_date: str | None = None
    # Timestamp of the newest record already counted.
    watermark: int | None = None
    # The current half hour (its start timestamp) and the pulses booked to it so far.
    interval_start: int | None = None
    interval_pulses: int = 0
    # The half hour before it. Kept apart because its last minute's record arrives after
    # the boundary, and a catch-up can bring more of it later still.
    last_interval_start: int | None = None
    last_interval_pulses: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> EnergyState:
        if not data:
            return cls()
        return cls(
            total_pulses=int(data.get("total_pulses", 0)),
            daily_pulses=int(data.get("daily_pulses", 0)),
            daily_date=data.get("daily_date"),
            # 0 was saved by 0.1.0 when the Powerpal reported an empty history; it means none.
            watermark=data.get("watermark") or None,
            interval_start=data.get("interval_start"),
            interval_pulses=int(data.get("interval_pulses", 0)),
            last_interval_start=data.get("last_interval_start"),
            last_interval_pulses=data.get("last_interval_pulses"),
        )


@dataclass(frozen=True, slots=True)
class CountedRecord:
    """A record that was new, and so has been added to the totals."""

    measurement: Measurement
    # Seconds since the previously counted record, or None for the first one ever.
    interval_s: int | None
    clock_reset: bool = False


class EnergyAccumulator:
    """Counts each record once, and books it to the day it was measured on."""

    def __init__(self, state: EnergyState, tz: tzinfo) -> None:
        self.state = state
        self._tz = tz

    @property
    def watermark(self) -> int | None:
        return self.state.watermark

    def set_watermark(self, timestamp: int) -> None:
        """Start counting after `timestamp`, e.g. on first setup, to skip old history."""
        self.state.watermark = timestamp

    def shift_watermark(self, seconds: int) -> None:
        """Move the watermark with the Powerpal's clock after it has been set by `seconds`."""
        if self.state.watermark is not None:
            self.state.watermark += seconds

    def local_date(self, timestamp: int) -> date:
        return datetime.fromtimestamp(timestamp, self._tz).date()

    def add(self, measurement: Measurement) -> CountedRecord | None:
        """Count a record. Returns None if it had already been counted."""
        state = self.state
        clock_reset = False
        interval_s: int | None = None
        if state.watermark is not None:
            if measurement.timestamp <= state.watermark:
                if state.watermark - measurement.timestamp < CLOCK_RESET_THRESHOLD_S:
                    return None
                clock_reset = True
            elif measurement.timestamp - state.watermark < MIN_RECORD_SPACING_S:
                # Already counted under its old timestamp. Follow the new one, so the
                # records after it, on the shifted minute grid, line up.
                state.watermark = measurement.timestamp
                return None
            else:
                interval_s = measurement.timestamp - state.watermark

        # The record's own timestamp decides the day, not the time it arrived: history
        # replayed after midnight belongs to yesterday, and yesterday's total is gone.
        record_date = self.local_date(measurement.timestamp)
        self.roll_day(record_date)
        if state.daily_date == record_date.isoformat():
            state.daily_pulses += measurement.pulses
        self._book_interval(measurement)

        state.total_pulses += measurement.pulses
        state.watermark = measurement.timestamp
        return CountedRecord(measurement=measurement, interval_s=interval_s, clock_reset=clock_reset)

    def roll_day(self, today: date) -> bool:
        """Start a new daily total if `today` is later than the current one's day."""
        state = self.state
        if state.daily_date is not None and date.fromisoformat(state.daily_date) >= today:
            return False
        state.daily_date = today.isoformat()
        state.daily_pulses = 0
        return True

    def roll_interval(self, start: int) -> bool:
        """Start a new half hour at `start` if it's later than the current one.

        Called by the clock at each boundary as well as by records, so the live figure
        resets on time even before the boundary minute's record has arrived.
        """
        state = self.state
        if state.interval_start is not None and start <= state.interval_start:
            return False
        if state.interval_start is not None and start == state.interval_start + INTERVAL_S:
            state.last_interval_start, state.last_interval_pulses = state.interval_start, state.interval_pulses
        else:
            # Nothing is known about the half hour just gone (first run, or an outage
            # spanning more than one). A catch-up can still fill it in.
            state.last_interval_start, state.last_interval_pulses = start - INTERVAL_S, 0
        state.interval_start = start
        state.interval_pulses = 0
        return True

    def _book_interval(self, measurement: Measurement) -> None:
        """Book a record to the half hour its own timestamp falls in."""
        state = self.state
        start = interval_start_of(measurement.timestamp)
        self.roll_interval(start)
        if start == state.interval_start:
            state.interval_pulses += measurement.pulses
        elif start == state.last_interval_start and state.last_interval_pulses is not None:
            state.last_interval_pulses += measurement.pulses
        # Older than that: it's in the totals, and the half hour it belongs to is gone.
