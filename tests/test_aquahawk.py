"""Offline compatibility tests for the AquaHawk integration."""

import json
from pathlib import Path
from typing import Any, Dict, List, Tuple
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from aquahawk_client import AquaHawkClient, AuthenticationError
from aquahawk_client.types import Usage
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import UnitOfVolume

from custom_components.aquahawk import async_setup_entry, async_unload_entry
from custom_components.aquahawk.const import (
    CONF_ACCOUNT_NUMBER,
    CONF_HOSTNAME,
    CONF_PASSWORD,
    CONF_USERNAME,
    DOMAIN,
    Period,
)
from custom_components.aquahawk.sensor import (
    AquaHawkSensor,
    async_setup_entry as async_setup_sensor_entry,
)

SAMPLE_USAGE_PAYLOAD: Dict[str, Any] = {
    "success": True,
    "message": "",
    "total": 1,
    "firstTime": "2026-01-01T00:00:00+00:00",
    "lastTime": "2026-01-02T00:00:00+00:00",
    "timeseries": [
        {
            "interval": "1 day",
            "timezone": "UTC",
            "timestamp": "2026-01-01T00:00:00+00:00",
            "startTime": "2026-01-01T00:00:00+00:00",
            "endTime": "2026-01-02T00:00:00+00:00",
            "msec": 86400000,
            "waterUse": {
                "num": 1,
                "min": 10.0,
                "max": 10.0,
                "sum": 10.0,
                "sumSq": 100.0,
                "sumIx": 1.0,
                "gallons": 42.5,
                "thousand gallons": 0.0425,
                "hundred gallons": 0.425,
                "cubic meters": 0.16,
                "liters": 160.88,
                "thousand cubic feet": 0.00568,
                "hundred cubic feet": 0.0568,
                "cubic feet": 5.68,
                "acre inches": 0.0015,
                "acre feet": 0.00013,
            },
        }
    ],
}


class _FakeResponse:
    """Minimal async context manager imitating aiohttp.ClientResponse."""

    def __init__(self, json_body: Any = None, text_body: str = "") -> None:
        self._json_body = json_body
        self._text_body = text_body

    def raise_for_status(self) -> None:
        return None

    async def json(self) -> Any:
        return self._json_body

    async def text(self) -> str:
        return self._text_body

    async def __aenter__(self) -> "_FakeResponse":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False


class _FakeSession:
    """Offline fake aiohttp.ClientSession for testing AquaHawkClient."""

    def __init__(
        self, login_payload: Dict[str, Any], timeseries_payload: Dict[str, Any]
    ) -> None:
        self._base_url: Any = None
        self._login_payload = login_payload
        self._timeseries_payload = timeseries_payload
        self.requests: List[Tuple[str, str]] = []

    def post(self, uri: str, headers: Dict[str, str], data: Any) -> _FakeResponse:
        self.requests.append(("POST", uri))
        return _FakeResponse(json_body=self._login_payload)

    def get(self, uri: str, headers: Dict[str, str]) -> _FakeResponse:
        self.requests.append(("GET", uri))
        return _FakeResponse(text_body=json.dumps(self._timeseries_payload))


class TestAquaHawkIntegration(unittest.IsolatedAsyncioTestCase):
    """Offline tests verifying AquaHawk integration and client compatibility."""

    def test_manifest_requirements_and_version(self) -> None:
        """Verify manifest declares upgraded client and next patch version."""
        manifest_path = (
            Path(__file__).resolve().parents[1]
            / "custom_components"
            / "aquahawk"
            / "manifest.json"
        )
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["domain"], DOMAIN)
        self.assertEqual(manifest["requirements"], ["aquahawk-client==0.0.6"])
        self.assertEqual(manifest["version"], "0.0.16")

    async def test_sensor_updates_with_real_aquahawk_client(self) -> None:
        """Exercise AquaHawkClient 0.0.6 end-to-end with AquaHawkSensor offline."""
        fake_session = _FakeSession({"success": True}, SAMPLE_USAGE_PAYLOAD)
        client = AquaHawkClient(
            "12345",
            "city.aquahawk.us",
            "demo-user",
            "demo-cred",
            session=fake_session,  # type: ignore[arg-type]
        )

        today_sensor = AquaHawkSensor(client, Period.PERIOD_TODAY)
        year_sensor = AquaHawkSensor(client, Period.PERIOD_THIS_YEAR)

        self.assertEqual(
            today_sensor.unique_id, f"aquahawk-12345-{Period.PERIOD_TODAY}"
        )
        self.assertEqual(
            year_sensor.unique_id, f"aquahawk-12345-{Period.PERIOD_THIS_YEAR}"
        )
        self.assertEqual(today_sensor.native_unit_of_measurement, UnitOfVolume.GALLONS)
        self.assertEqual(today_sensor.state_class, SensorStateClass.TOTAL_INCREASING)
        self.assertEqual(today_sensor.device_class, SensorDeviceClass.WATER)

        await today_sensor.async_update()
        await year_sensor.async_update()

        self.assertTrue(today_sensor.available)
        self.assertEqual(today_sensor.native_value, 42.5)
        self.assertTrue(year_sensor.available)
        self.assertEqual(year_sensor.native_value, 42.5)
        self.assertIn(("POST", "/login"), fake_session.requests)
        self.assertTrue(
            any(
                method == "GET" and uri.startswith("/timeseries?")
                for method, uri in fake_session.requests
            )
        )

    async def test_client_authentication_failure_marks_sensor_unavailable(self) -> None:
        """Verify AuthenticationError from AquaHawkClient marks sensor unavailable."""
        fake_session = _FakeSession({"success": False}, SAMPLE_USAGE_PAYLOAD)
        client = AquaHawkClient(
            "12345",
            "city.aquahawk.us",
            "demo-user",
            "demo-cred",
            session=fake_session,  # type: ignore[arg-type]
        )

        with self.assertRaises(AuthenticationError):
            await client.authenticate()

        sensor = AquaHawkSensor(client, Period.PERIOD_TODAY)
        await sensor.async_update()
        self.assertFalse(sensor.available)

    async def test_sensor_handles_missing_water_use(self) -> None:
        """Verify sensor marks itself unavailable when water_use is absent."""
        empty_payload = json.loads(json.dumps(SAMPLE_USAGE_PAYLOAD))
        empty_payload["timeseries"][0]["waterUse"] = None
        usage = Usage.from_json(json.dumps(empty_payload))

        client = MagicMock(spec=AquaHawkClient)
        client.account_number = "12345"
        client.get_usage_today = AsyncMock(return_value=usage)

        sensor = AquaHawkSensor(client, Period.PERIOD_TODAY)
        await sensor.async_update()
        self.assertFalse(sensor.available)

    async def test_setup_and_unload_entry(self) -> None:
        """Verify integration entry setup, sensor platform setup, and unload."""
        hass = MagicMock()
        hass.data = {}
        hass.config_entries = MagicMock()
        hass.config_entries.async_forward_entry_setups = AsyncMock(return_value=True)
        hass.config_entries.async_forward_entry_unload = AsyncMock(return_value=True)

        unsub = MagicMock()
        entry = MagicMock()
        entry.entry_id = "entry-1"
        entry.options = {}
        entry.data = {
            CONF_ACCOUNT_NUMBER: "12345",
            CONF_HOSTNAME: "city.aquahawk.us",
            CONF_USERNAME: "demo-user",
            CONF_PASSWORD: "demo-cred",
        }
        entry.add_update_listener = MagicMock(return_value=unsub)

        self.assertTrue(await async_setup_entry(hass, entry))
        self.assertIn(entry.entry_id, hass.data[DOMAIN])

        added_entities: List[AquaHawkSensor] = []

        def _add_entities(
            entities: List[AquaHawkSensor], update_before_add: bool = False
        ) -> None:
            self.assertTrue(update_before_add)
            added_entities.extend(entities)

        with patch(
            "custom_components.aquahawk.sensor.AquaHawkClient"
        ) as mock_client_cls:
            mock_instance = MagicMock()
            mock_instance.account_number = "12345"
            mock_client_cls.return_value = mock_instance
            await async_setup_sensor_entry(hass, entry, _add_entities)

        self.assertEqual(len(added_entities), 2)
        self.assertEqual(
            {s.period for s in added_entities},
            {Period.PERIOD_TODAY, Period.PERIOD_THIS_YEAR},
        )

        self.assertTrue(await async_unload_entry(hass, entry))
        unsub.assert_called_once()
        self.assertNotIn(entry.entry_id, hass.data[DOMAIN])
