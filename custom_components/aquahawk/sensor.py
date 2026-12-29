"""AquaHawk sensor platform."""

from datetime import date, datetime, timedelta, timezone, tzinfo
import logging
from typing import Any, Dict, Optional

from aquahawk_client import AquaHawkClient
from aquahawk_client.types import Usage
from homeassistant import config_entries, core
from homeassistant.components.sensor import (
    PLATFORM_SCHEMA,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfVolume
import homeassistant.helpers.config_validation as cv
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .const import (
    CONF_ACCOUNT_NUMBER,
    CONF_HOSTNAME,
    CONF_PASSWORD,
    CONF_USERNAME,
    DOMAIN,
    Period,
)

_LOGGER = logging.getLogger(__name__)
# Time between updating data from AquaHawk
SCAN_INTERVAL = timedelta(minutes=5)

PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend(
    {
        vol.Optional(CONF_HOSTNAME): cv.string,
        vol.Required(CONF_ACCOUNT_NUMBER): cv.string,
        vol.Optional(CONF_USERNAME): cv.string,
        vol.Optional(CONF_PASSWORD): cv.string,
    }
)

WATER_ICON = "mdi:water"
ATTR_STATUS = "status"
STATUS_WAITING_FOR_DATA = "waiting_for_data"


def _entry_local_date(start_time: datetime, tz: tzinfo) -> date:
    """Convert a timeseries start_time (naive treated as UTC) to a local date."""
    if start_time.tzinfo is None:
        start_time = start_time.replace(tzinfo=timezone.utc)
    return start_time.astimezone(tz).date()


async def async_setup_entry(
    hass: core.HomeAssistant,
    config_entry: config_entries.ConfigEntry,
    async_add_entities,
) -> None:
    """Setup sensors from a config entry created in the integrations UI."""
    config = hass.data[DOMAIN][config_entry.entry_id]
    # Update our config to include new repos and remove those that have been removed.
    if config_entry.options:
        config.update(config_entry.options)
    aquahawk = AquaHawkClient(
        config.get(CONF_ACCOUNT_NUMBER),
        config.get(CONF_HOSTNAME),
        config.get(CONF_USERNAME),
        config.get(CONF_PASSWORD),
    )
    sensors = [
        AquaHawkSensor(aquahawk, Period.PERIOD_TODAY),
        AquaHawkSensor(aquahawk, Period.PERIOD_THIS_YEAR),
    ]

    async_add_entities(sensors, update_before_add=True)


class AquaHawkSensor(SensorEntity):
    """Representation of a AquaHawk usage sensor."""

    _attr_icon = WATER_ICON
    _attr_native_unit_of_measurement = UnitOfVolume.GALLONS
    _attr_state_class: SensorStateClass = SensorStateClass.TOTAL_INCREASING
    _attr_device_class = SensorDeviceClass.WATER
    _attr_suggested_unit_of_measurement = UnitOfVolume.GALLONS
    _attr_suggested_display_precision = 1

    def __init__(self, aquahawk: AquaHawkClient, period: Period) -> None:
        super().__init__()
        self.aquahawk = aquahawk
        self.period = period
        self._attr_unique_id = f"aquahawk-{self.aquahawk.account_number}-{self.period}"

        if self.period == Period.PERIOD_THIS_YEAR:
            self._attr_name = f"AquaHawk Yearly (account: {aquahawk.account_number})"
        elif self.period == Period.PERIOD_TODAY:
            self._attr_name = f"AquaHawk Today (account: {aquahawk.account_number})"

        self._attr_available = True

    async def _async_get_local_timezone(self) -> tzinfo:
        """Return Home Assistant's configured local timezone or default fallback."""
        hass_tz_name = getattr(getattr(self.hass, "config", None), "time_zone", None)
        if isinstance(hass_tz_name, str) and hass_tz_name:
            hass_tz = await dt_util.async_get_time_zone(hass_tz_name)
            if hass_tz is not None:
                return hass_tz
        return dt_util.get_default_time_zone()

    async def _async_extract_today_gallons(self, usage: Usage) -> Optional[float]:
        """Return today's gallons from a daily response, or None if pending."""
        if not usage.timeseries:
            return None

        fallback_tz = await self._async_get_local_timezone()
        tz_cache: Dict[str, Optional[tzinfo]] = {}

        async def _resolve_timezone(tz_name: Any) -> Optional[tzinfo]:
            if not isinstance(tz_name, str) or not tz_name:
                return None
            if tz_name not in tz_cache:
                tz_cache[tz_name] = await dt_util.async_get_time_zone(tz_name)
            return tz_cache[tz_name]

        provider_tz: tzinfo = fallback_tz
        for entry in usage.timeseries:
            resolved = await _resolve_timezone(entry.timezone)
            if resolved is not None:
                provider_tz = resolved
                break

        now_utc = dt_util.utcnow()

        for entry in reversed(usage.timeseries):
            if entry.start_time is None:
                continue
            entry_tz = await _resolve_timezone(entry.timezone) or provider_tz
            today_date = now_utc.astimezone(entry_tz).date()
            entry_date = _entry_local_date(entry.start_time, entry_tz)
            if entry_date != today_date:
                continue
            if entry.water_use is not None and entry.water_use.gallons is not None:
                return entry.water_use.gallons

        return None

    async def async_update(self) -> None:
        """Fetch latest usage data from AquaHawk."""
        try:
            if self.period == Period.PERIOD_THIS_YEAR:
                usage = await self.aquahawk.get_usage_this_year()
                if (
                    usage is None
                    or usage.success is not True
                    or not usage.timeseries
                    or usage.timeseries[-1].water_use is None
                    or usage.timeseries[-1].water_use.gallons is None
                ):
                    self._attr_available = False
                    self._attr_extra_state_attributes = None
                    return

                self._attr_native_value = usage.timeseries[-1].water_use.gallons
                self._attr_available = True
                self._attr_extra_state_attributes = None
                return

            if self.period == Period.PERIOD_TODAY:
                usage = await self.aquahawk.get_usage_today()
                if (
                    usage is None
                    or usage.success is not True
                    or usage.timeseries is None
                ):
                    self._attr_available = False
                    self._attr_extra_state_attributes = None
                    return

                today_gallons = await self._async_extract_today_gallons(usage)
                if today_gallons is None:
                    self._attr_available = True
                    self._attr_native_value = None
                    self._attr_extra_state_attributes = {
                        ATTR_STATUS: STATUS_WAITING_FOR_DATA
                    }
                    _LOGGER.debug(
                        "AquaHawk daily reading not yet available; waiting for data"
                    )
                    return

                self._attr_native_value = today_gallons
                self._attr_available = True
                self._attr_extra_state_attributes = None
                return

            self._attr_available = False
            self._attr_extra_state_attributes = None
        except Exception as err:
            self._attr_available = False
            self._attr_extra_state_attributes = None
            _LOGGER.error(
                "Error retrieving %s data from AquaHawk (%s)",
                self.period.value,
                type(err).__name__,
            )
