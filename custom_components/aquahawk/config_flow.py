"""Config flow for the AquaHawk integration."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging
from typing import Any, Dict, Optional

import aiohttp
from aquahawk_client import AquaHawkClient, AuthenticationError
from homeassistant import config_entries, core
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_create_clientsession
import homeassistant.helpers.config_validation as cv
import voluptuous as vol

from .const import (
    CONF_ACCOUNT_NUMBER,
    CONF_HOSTNAME,
    CONF_PASSWORD,
    CONF_USERNAME,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

AUTH_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_ACCOUNT_NUMBER): cv.string,
        vol.Required(CONF_HOSTNAME): cv.string,
        vol.Required(CONF_USERNAME): cv.string,
        vol.Required(CONF_PASSWORD): cv.string,
    }
)


class CannotConnect(HomeAssistantError):
    """Error to indicate we cannot connect to AquaHawk."""


class InvalidAuth(HomeAssistantError):
    """Error to indicate AquaHawk authentication failed."""


@asynccontextmanager
async def _async_auth_session(
    hass: core.HomeAssistant,
) -> AsyncIterator[aiohttp.ClientSession]:
    """Yield a short-lived Home Assistant client session and detach it on exit."""
    session = async_create_clientsession(hass, auto_cleanup=False)
    try:
        yield session
    finally:
        session.detach()


async def validate_auth(
    account_number: str,
    hostname: str,
    username: str,
    password: str,
    hass: core.HomeAssistant,
) -> None:
    """Validate AquaHawk credentials against the AquaHawk API.

    Uses a dedicated short-lived Home Assistant aiohttp session so client
    base-URL mutation never affects the shared session. Raises InvalidAuth
    for rejected credentials or CannotConnect for connection/response errors.
    """
    async with _async_auth_session(hass) as session:
        try:
            aquahawk = AquaHawkClient(
                account_number,
                hostname,
                username,
                password,
                session=session,
            )
            await aquahawk.authenticate()
        except AuthenticationError as err:
            raise InvalidAuth("Invalid AquaHawk credentials") from err
        except aiohttp.ClientResponseError as err:
            if err.status in (401, 403):
                raise InvalidAuth("Invalid AquaHawk credentials") from err
            raise CannotConnect("Failed to connect to AquaHawk") from err
        except (
            aiohttp.ClientError,
            TimeoutError,
            OSError,
            ValueError,
            TypeError,
            AttributeError,
        ) as err:
            raise CannotConnect("Failed to connect to AquaHawk") from err


class AquahawkConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """AquaHawk Custom config flow."""

    data: Optional[Dict[str, Any]] = None

    async def async_step_user(
        self, user_input: Optional[Dict[str, Any]] = None
    ) -> config_entries.ConfigFlowResult:
        """Invoked when a user initiates a flow via the user interface."""
        errors: Dict[str, str] = {}
        if user_input is not None:
            try:
                await validate_auth(
                    user_input[CONF_ACCOUNT_NUMBER],
                    user_input[CONF_HOSTNAME],
                    user_input[CONF_USERNAME],
                    user_input[CONF_PASSWORD],
                    self.hass,
                )
            except InvalidAuth:
                _LOGGER.debug("AquaHawk authentication failed")
                errors["base"] = "auth"
            except CannotConnect as err:
                cause = (
                    type(err.__cause__).__name__
                    if err.__cause__
                    else type(err).__name__
                )
                _LOGGER.debug("Failed to connect to AquaHawk (%s)", cause)
                errors["base"] = "cannot_connect"
            except Exception as err:
                _LOGGER.error(
                    "Unexpected error validating AquaHawk credentials (%s)",
                    type(err).__name__,
                )
                errors["base"] = "unknown"
            else:
                self.data = user_input
                return self.async_create_entry(title="AquaHawk", data=self.data)

        return self.async_show_form(
            step_id="user", data_schema=AUTH_SCHEMA, errors=errors
        )
