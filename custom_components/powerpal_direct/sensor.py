# SPDX-FileCopyrightText: 2026 gurrier <https://github.com/gurrier>
# SPDX-License-Identifier: GPL-3.0-only
"""Sensors for Powerpal Direct."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import PowerpalConfigEntry, PowerpalCoordinator
from .energy import INTERVAL_S
from .entity import PowerpalEntity
from .protocol import RECORD_INTERVAL_S


@dataclass(frozen=True, kw_only=True)
class PowerpalSensorDescription(SensorEntityDescription):
    value_fn: Callable[[PowerpalCoordinator], float | int | str | datetime | None]
    available_fn: Callable[[PowerpalCoordinator], bool] = lambda c: True
    attributes_fn: Callable[[PowerpalCoordinator], dict[str, Any]] | None = None
    last_reset_fn: Callable[[PowerpalCoordinator], datetime | None] | None = None
    # What the generic homeassistant.update_entity action does to this sensor.
    refresh_fn: Callable[[PowerpalCoordinator], Awaitable[None]] | None = None


def _local(timestamp: int | None) -> str | None:
    return None if timestamp is None else dt_util.as_local(dt_util.utc_from_timestamp(timestamp)).isoformat()


def _half_hour_attributes(coordinator: PowerpalCoordinator) -> dict[str, Any]:
    """The half hour being counted, the one before it, and how far the records reach."""
    state = coordinator.energy.state
    last_kwh = coordinator.last_half_hour_kwh
    return {
        "period_start": _local(state.interval_start),
        "period_end": _local(None if state.interval_start is None else state.interval_start + INTERVAL_S),
        # Where counted energy ends: the minute in progress isn't in any record yet.
        "records_to": _local(None if state.watermark is None else state.watermark + RECORD_INTERVAL_S),
        "last_period": None if last_kwh is None else round(last_kwh, 3),
        "last_period_kw": None if last_kwh is None else round(last_kwh * 3600 / INTERVAL_S, 3),
        "last_period_start": _local(state.last_interval_start),
    }


def _power_measured_over(coordinator: PowerpalCoordinator) -> str | None:
    """Words for the span the Power figure covers, so a refreshed one can be told apart."""
    span = coordinator.data.power_measured_over_s
    source = coordinator.data.power_source
    if span is None or source is None:
        return None
    if source == "since_last_pulse":
        return f"{span:.1f} s since the last pulse, so at most this"
    if source == "pulse_interval":
        return f"{span:.2f} s between the last two pulses"
    # A record: normally a whole number of minutes, but replayed history is re-stamped
    # by the Powerpal's clock offset, so a record can follow one by 58 s or 62 s.
    if span % RECORD_INTERVAL_S == 0:
        return f"{round(span / RECORD_INTERVAL_S)} min"
    return f"{span:.0f} s"


SENSORS: tuple[PowerpalSensorDescription, ...] = (
    # Named, classed and categorised like the ESP32 gateway's entities, so that taking over
    # their entity IDs carries their history and statistics on without conflicts.
    PowerpalSensorDescription(
        key="power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
        value_fn=lambda c: c.data.power_w,
        available_fn=lambda c: c.power_available,
        attributes_fn=lambda c: {"measured_over": _power_measured_over(c)},
        refresh_fn=lambda c: c.async_refresh_power(),
    ),
    PowerpalSensorDescription(
        key="energy",
        translation_key="energy",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        value_fn=lambda c: c.total_kwh,
    ),
    PowerpalSensorDescription(
        key="daily_energy",
        translation_key="daily_energy",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        value_fn=lambda c: c.daily_kwh,
    ),
    # For demand tariffs: energy in the half hour by the records' own timestamps, so the
    # boundary minute's record (which arrives after the boundary) and anything replayed
    # after an outage land in the half hour they belong to. Resets on the clock.
    PowerpalSensorDescription(
        key="half_hour_energy",
        translation_key="half_hour_energy",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        value_fn=lambda c: c.half_hour_kwh,
        available_fn=lambda c: c.energy.state.interval_start is not None,
        attributes_fn=_half_hour_attributes,
        last_reset_fn=lambda c: None if (s := c.energy.state.interval_start) is None else dt_util.utc_from_timestamp(s),
    ),
    PowerpalSensorDescription(
        key="battery",
        device_class=SensorDeviceClass.BATTERY,
        # The gateway's battery had long-term statistics (mean/min/max), so a state class
        # is needed for them to carry on; without one Home Assistant raises a repair issue.
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.data.battery,
    ),
    PowerpalSensorDescription(
        key="led_sensitivity",
        translation_key="led_sensitivity",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.data.led_sensitivity,
    ),
    PowerpalSensorDescription(
        key="last_reading",
        translation_key="last_reading",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda c: c.data.last_record,
    ),
    # The per-reading sensors have no state class, like the gateway's: their hourly
    # statistics would only repeat what Total Energy's and Power's already say.
    PowerpalSensorDescription(
        key="last_pulses",
        translation_key="last_pulses",
        value_fn=lambda c: c.data.last_pulses,
    ),
    PowerpalSensorDescription(
        key="last_watt_hours",
        translation_key="last_watt_hours",
        # Not the energy device class: that's for totals, and this is one reading's worth.
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        value_fn=lambda c: c.last_watt_hours,
    ),
    PowerpalSensorDescription(
        key="last_cost",
        translation_key="last_cost",
        suggested_display_precision=6,
        value_fn=lambda c: c.last_cost,
    ),
    PowerpalSensorDescription(
        key="device_id",
        translation_key="device_id",
        value_fn=lambda c: c.data.identity.device_id if c.data.identity else None,
    ),
    PowerpalSensorDescription(
        key="last_cloud_upload",
        translation_key="last_cloud_upload",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.cloud.last_upload,
    ),
    PowerpalSensorDescription(
        key="advertisement_rssi",
        translation_key="advertisement_rssi",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.data.advertisement_rssi,
    ),
    PowerpalSensorDescription(
        key="advertisement_rate",
        translation_key="advertisement_rate",
        native_unit_of_measurement="ads/min",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.data.advertisement_rate,
    ),
    PowerpalSensorDescription(
        key="clock_offset",
        translation_key="clock_offset",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.data.clock_offset,
    ),
    PowerpalSensorDescription(
        key="connected_via",
        translation_key="connected_via",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.data.connected_via,
    ),
    PowerpalSensorDescription(
        key="last_stall",
        translation_key="last_stall",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.data.last_stall,
    ),
    PowerpalSensorDescription(
        key="history_oldest",
        translation_key="history_oldest",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda c: c.data.history_oldest,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: PowerpalConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        (PowerpalLastStallSensor if description.key == "last_stall" else PowerpalSensor)(coordinator, description)
        for description in SENSORS
    )


class PowerpalSensor(PowerpalEntity, SensorEntity):
    entity_description: PowerpalSensorDescription
    _entity_domain = "sensor"

    def __init__(self, coordinator: PowerpalCoordinator, description: PowerpalSensorDescription) -> None:
        super().__init__(coordinator, description)
        if description.key == "last_cost":
            self._attr_native_unit_of_measurement = coordinator.hass.config.currency

    @property
    def available(self) -> bool:
        return self.entity_description.available_fn(self.coordinator)

    @property
    def native_value(self) -> float | int | str | datetime | None:
        return self.entity_description.value_fn(self.coordinator)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if (attributes_fn := self.entity_description.attributes_fn) is None:
            return None
        return attributes_fn(self.coordinator)

    @property
    def last_reset(self) -> datetime | None:
        if (last_reset_fn := self.entity_description.last_reset_fn) is None:
            return None
        return last_reset_fn(self.coordinator)

    async def async_update(self) -> None:
        """Serve homeassistant.update_entity: for Power, a Refresh from the Powerpal."""
        if (refresh_fn := self.entity_description.refresh_fn) is not None and self.enabled:
            await refresh_fn(self.coordinator)
            return
        await super().async_update()


class PowerpalLastStallSensor(PowerpalSensor, RestoreSensor):
    """Kept across restarts, like the gateway's, since stalls are rare and worth remembering."""

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self.coordinator.data.last_stall is None and (last := await self.async_get_last_sensor_data()):
            self.coordinator.data.last_stall = last.native_value  # type: ignore[assignment]
