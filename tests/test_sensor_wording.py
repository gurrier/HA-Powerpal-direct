# SPDX-FileCopyrightText: 2026 gurrier <https://github.com/gurrier>
# SPDX-License-Identifier: GPL-3.0-only
"""The words Power's measured_over attribute uses for each kind of figure."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from custom_components.powerpal_direct.sensor import _power_measured_over


@pytest.mark.parametrize(
    ("span", "source", "expected"),
    [
        (None, None, None),
        (60, "record", "1 min"),
        (900, "record", "15 min"),
        # Replayed history is re-stamped by the clock offset, so records can be 58 s apart.
        (58, "record", "58 s"),
        (0.467, "pulse_interval", "0.47 s between the last two pulses"),
        (12.0, "since_last_pulse", "12.0 s since the last pulse, so at most this"),
    ],
)
def test_power_measured_over(span: float | None, source: str | None, expected: str | None) -> None:
    coordinator = MagicMock()
    coordinator.data.power_measured_over_s = span
    coordinator.data.power_source = source
    assert _power_measured_over(coordinator) == expected
