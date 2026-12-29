"""Offline compatibility tests for the AquaHawk integration."""

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
import warnings

import aiohttp
from aquahawk_client import AquaHawkClient, AuthenticationError
from aquahawk_client.types import Usage
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import UnitOfVolume
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.aiohttp_client import (
    async_create_clientsession,
    async_get_clientsession,
)

from custom_components.aquahawk import async_setup_entry, async_unload_entry
from custom_components.aquahawk.config_flow import (
    AUTH_SCHEMA,
    AquahawkConfigFlow,
    validate_auth,
)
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

    def __init__(
        self,
        json_body: Any = None,
        text_body: str = "",
        status_error: Optional[Exception] = None,
        json_error: Optional[Exception] = None,
    ) -> None:
        self._json_body = json_body
        self._text_body = text_body
        self._status_error = status_error
        self._json_error = json_error

    def raise_for_status(self) -> None:
        if self._status_error is not None:
            raise self._status_error
        return None

    async def json(self) -> Any:
        if self._json_error is not None:
            raise self._json_error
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
        self,
        login_payload: Any,
        timeseries_payload: Dict[str, Any],
        post_error: Optional[Exception] = None,
        post_status_error: Optional[Exception] = None,
        post_json_error: Optional[Exception] = None,
    ) -> None:
        self._base_url: Any = None
        self._login_payload = login_payload
        self._timeseries_payload = timeseries_payload
        self._post_error = post_error
        self._post_status_error = post_status_error
        self._post_json_error = post_json_error
        self.detached = False
        self.requests: List[Tuple[str, str]] = []

    def detach(self) -> None:
        self.detached = True

    def post(self, uri: str, headers: Dict[str, str], data: Any) -> _FakeResponse:
        self.requests.append(("POST", uri))
        if self._post_error is not None:
            raise self._post_error
        return _FakeResponse(
            json_body=self._login_payload,
            status_error=self._post_status_error,
            json_error=self._post_json_error,
        )

    def get(self, uri: str, headers: Dict[str, str]) -> _FakeResponse:
        self.requests.append(("GET", uri))
        return _FakeResponse(text_body=json.dumps(self._timeseries_payload))


class _ListLogHandler(logging.Handler):
    """In-memory logging handler for asserting logs do not leak credentials."""

    def __init__(self) -> None:
        super().__init__()
        self.messages: List[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(self.format(record))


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
        self.assertEqual(manifest["version"], "0.0.17")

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


class TestAquaHawkConfigFlow(unittest.IsolatedAsyncioTestCase):
    """Offline tests verifying AquaHawk config flow auth, session isolation, and retries."""

    @staticmethod
    def _load_translations() -> Dict[str, Any]:
        translations_path = (
            Path(__file__).resolve().parents[1]
            / "custom_components"
            / "aquahawk"
            / "translations"
            / "en.json"
        )
        return json.loads(translations_path.read_text(encoding="utf-8"))

    @staticmethod
    def _make_flow() -> Tuple[AquahawkConfigFlow, MagicMock]:
        hass = MagicMock()
        hass.data = {}
        hass.bus = MagicMock()
        flow = AquahawkConfigFlow()
        flow.hass = hass
        return flow, hass

    @staticmethod
    def _sample_input(
        hostname: str = "city.aquahawk.us",
        username: str = "demo-user",
        cred: str = "demo-cred-value",
    ) -> Dict[str, str]:
        return {
            CONF_ACCOUNT_NUMBER: "12345",
            CONF_HOSTNAME: hostname,
            CONF_USERNAME: username,
            CONF_PASSWORD: cred,
        }

    @staticmethod
    async def _run_step_with_session(
        flow: AquahawkConfigFlow,
        user_input: Dict[str, str],
        session: _FakeSession,
    ) -> Tuple[Any, List[str], MagicMock]:
        logger = logging.getLogger("custom_components.aquahawk.config_flow")
        handler = _ListLogHandler()
        old_level = logger.level
        logger.setLevel(logging.DEBUG)
        logger.addHandler(handler)
        try:
            with patch(
                "custom_components.aquahawk.config_flow.async_create_clientsession",
                return_value=session,
            ) as mock_create_session:
                result = await flow.async_step_user(user_input)
        finally:
            logger.removeHandler(handler)
            logger.setLevel(old_level)
        return result, handler.messages, mock_create_session

    def test_validate_auth_docstring_describes_aquahawk(self) -> None:
        """Verify stale GitHub docstring has been replaced."""
        doc = validate_auth.__doc__ or ""
        self.assertIn("AquaHawk", doc)
        self.assertNotIn("GitHub", doc)

    async def test_initial_step_shows_form(self) -> None:
        """Verify initial user step renders form with empty errors."""
        flow, _ = self._make_flow()
        result = await flow.async_step_user()
        self.assertEqual(result["type"], FlowResultType.FORM)
        self.assertEqual(result["step_id"], "user")
        self.assertEqual(result["data_schema"], AUTH_SCHEMA)
        self.assertEqual(result["errors"], {})

    async def test_auth_success_uses_isolated_ha_session_without_shared_mutation(
        self,
    ) -> None:
        """Verify awaited auth uses a dedicated HA session, cleans it up, and leaves shared session untouched."""
        flow, hass = self._make_flow()
        user_input = self._sample_input()
        connector = aiohttp.TCPConnector()
        created_sessions: List[aiohttp.ClientSession] = []
        posted_uris: List[str] = []

        def _track_create_session(
            target_hass: Any, **kwargs: Any
        ) -> aiohttp.ClientSession:
            session = async_create_clientsession(target_hass, **kwargs)
            created_sessions.append(session)
            return session

        def _fake_post(
            _self: aiohttp.ClientSession, uri: str, **kwargs: Any
        ) -> _FakeResponse:
            posted_uris.append(uri)
            return _FakeResponse(json_body={"success": True})

        try:
            with (
                warnings.catch_warnings(record=True) as caught_warnings,
                patch(
                    "homeassistant.helpers.aiohttp_client._async_get_connector",
                    return_value=connector,
                ),
                patch(
                    "custom_components.aquahawk.config_flow.async_create_clientsession",
                    side_effect=_track_create_session,
                ),
                patch.object(aiohttp.ClientSession, "post", _fake_post),
            ):
                warnings.simplefilter("always", RuntimeWarning)
                shared_session = async_get_clientsession(hass)
                result = await flow.async_step_user(user_input)
                self.assertEqual(len(created_sessions), 1)
                auth_session = created_sessions[0]
                self.assertIsNot(auth_session, shared_session)
                self.assertTrue(auth_session.closed)
                self.assertFalse(shared_session.closed)
                self.assertIsNone(shared_session._base_url)
                self.assertFalse(connector.closed)
                shared_session.detach()
        finally:
            await connector.close()

        self.assertEqual(posted_uris, ["/login"])
        self.assertEqual(
            [w for w in caught_warnings if issubclass(w.category, RuntimeWarning)],
            [],
        )
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(result["title"], "AquaHawk")
        self.assertEqual(result["data"], user_input)

    async def test_invalid_credentials_show_auth_error_cleanup_and_no_leak(
        self,
    ) -> None:
        """Verify rejected auth and HTTP 401 show translated error, detach session, and leak no secrets."""
        translations = self._load_translations()
        http_401 = aiohttp.ClientResponseError(
            request_info=MagicMock(), history=(), status=401, message="Unauthorized"
        )
        cases = [
            ("login_false", _FakeSession({"success": False}, SAMPLE_USAGE_PAYLOAD)),
            (
                "http_401",
                _FakeSession(
                    {"success": False}, SAMPLE_USAGE_PAYLOAD, post_status_error=http_401
                ),
            ),
        ]

        for label, fake_session in cases:
            with self.subTest(case=label):
                flow, hass = self._make_flow()
                user_input = self._sample_input(
                    username=f"bad-user-{label}", cred=f"bad-cred-{label}"
                )
                result, logs, mock_create = await self._run_step_with_session(
                    flow, user_input, fake_session
                )

                mock_create.assert_called_once_with(hass, auto_cleanup=False)
                self.assertIn(("POST", "/login"), fake_session.requests)
                self.assertTrue(fake_session.detached)
                self.assertEqual(result["type"], FlowResultType.FORM)
                self.assertEqual(result["step_id"], "user")
                self.assertEqual(result["errors"], {"base": "auth"})
                self.assertTrue(translations["config"]["error"].get("auth"))
                self.assertIsNone(flow.data)

                combined = repr(result) + "\n" + "\n".join(logs)
                self.assertNotIn(f"bad-cred-{label}", combined)
                self.assertNotIn(f"bad-user-{label}", combined)

    async def test_connection_and_malformed_responses_show_cannot_connect_and_no_leak(
        self,
    ) -> None:
        """Verify connection errors and malformed/non-object responses map to cannot_connect and detach."""
        translations = self._load_translations()
        http_503 = aiohttp.ClientResponseError(
            request_info=MagicMock(),
            history=(),
            status=503,
            message="Service Unavailable",
        )
        failure_cases: List[Tuple[str, _FakeSession, str]] = [
            (
                "connection_error",
                _FakeSession(
                    {"success": True},
                    SAMPLE_USAGE_PAYLOAD,
                    post_error=aiohttp.ClientConnectionError("dns failure"),
                ),
                "city.aquahawk.us",
            ),
            (
                "timeout_error",
                _FakeSession(
                    {"success": True},
                    SAMPLE_USAGE_PAYLOAD,
                    post_error=TimeoutError("timed out"),
                ),
                "city.aquahawk.us",
            ),
            (
                "http_503",
                _FakeSession(
                    {"success": True},
                    SAMPLE_USAGE_PAYLOAD,
                    post_status_error=http_503,
                ),
                "city.aquahawk.us",
            ),
            (
                "invalid_hostname_port",
                _FakeSession({"success": True}, SAMPLE_USAGE_PAYLOAD),
                "city.aquahawk.us:invalidport",
            ),
            (
                "non_object_json_list",
                _FakeSession(["unexpected"], SAMPLE_USAGE_PAYLOAD),
                "city.aquahawk.us",
            ),
            (
                "non_object_json_null",
                _FakeSession(None, SAMPLE_USAGE_PAYLOAD),
                "city.aquahawk.us",
            ),
            (
                "invalid_json",
                _FakeSession(
                    None,
                    SAMPLE_USAGE_PAYLOAD,
                    post_json_error=json.JSONDecodeError("bad json", "<html>", 0),
                ),
                "city.aquahawk.us",
            ),
        ]

        for label, fake_session, hostname in failure_cases:
            with self.subTest(case=label):
                flow, hass = self._make_flow()
                user_input = self._sample_input(
                    hostname=hostname,
                    username=f"user-{label}",
                    cred=f"cred-{label}",
                )
                result, logs, mock_create = await self._run_step_with_session(
                    flow, user_input, fake_session
                )

                mock_create.assert_called_once_with(hass, auto_cleanup=False)
                self.assertTrue(fake_session.detached)
                self.assertEqual(result["type"], FlowResultType.FORM)
                self.assertEqual(result["step_id"], "user")
                self.assertEqual(result["errors"], {"base": "cannot_connect"})
                self.assertTrue(translations["config"]["error"].get("cannot_connect"))
                self.assertIsNone(flow.data)

                combined = repr(result) + "\n" + "\n".join(logs)
                self.assertNotIn(f"cred-{label}", combined)
                self.assertNotIn(f"user-{label}", combined)

    async def test_unexpected_error_shows_unknown_cleanup_and_no_leak(self) -> None:
        """Verify unexpected errors show translated unknown error, detach session, and leak no secrets."""
        translations = self._load_translations()
        flow, _ = self._make_flow()
        user_input = self._sample_input(cred="super-sensitive-value")
        fake_session = _FakeSession(
            {"success": True},
            SAMPLE_USAGE_PAYLOAD,
            post_error=RuntimeError("unexpected failure super-sensitive-value"),
        )

        result, logs, _ = await self._run_step_with_session(
            flow, user_input, fake_session
        )

        self.assertTrue(fake_session.detached)
        self.assertEqual(result["type"], FlowResultType.FORM)
        self.assertEqual(result["errors"], {"base": "unknown"})
        self.assertTrue(translations["config"]["error"].get("unknown"))
        self.assertIsNone(flow.data)
        self.assertNotIn("super-sensitive-value", repr(result) + "\n" + "\n".join(logs))

    async def test_retry_after_failures_creates_entry(self) -> None:
        """Verify user can retry after auth, connection, and malformed failures and succeed."""
        flow, _ = self._make_flow()
        bad_input = self._sample_input(cred="wrong-cred-value")
        good_input = self._sample_input(cred="right-cred-value")
        sessions = [
            _FakeSession({"success": False}, SAMPLE_USAGE_PAYLOAD),
            _FakeSession(
                {"success": True},
                SAMPLE_USAGE_PAYLOAD,
                post_error=aiohttp.ClientConnectionError("temporary outage"),
            ),
            _FakeSession(["malformed"], SAMPLE_USAGE_PAYLOAD),
            _FakeSession({"success": True}, SAMPLE_USAGE_PAYLOAD),
        ]

        with patch(
            "custom_components.aquahawk.config_flow.async_create_clientsession",
            side_effect=sessions,
        ):
            for expected_error in ("auth", "cannot_connect", "cannot_connect"):
                res = await flow.async_step_user(bad_input)
                self.assertEqual(res["type"], FlowResultType.FORM)
                self.assertEqual(res["errors"], {"base": expected_error})
                self.assertIsNone(flow.data)

            final = await flow.async_step_user(good_input)
            self.assertEqual(final["type"], FlowResultType.CREATE_ENTRY)
            self.assertEqual(final["title"], "AquaHawk")
            self.assertEqual(final["data"], good_input)
            self.assertEqual(flow.data, good_input)

        for session in sessions:
            self.assertIn(("POST", "/login"), session.requests)
            self.assertTrue(session.detached)
