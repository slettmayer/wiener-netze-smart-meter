"""Wiener Netze Smart Meter integration."""

import logging

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api_client import WienerNetzeApiClient
from .const import (
    CONF_AUTH_METHOD,
    CONF_KEYCLOAK_IDENTITY,
    CONF_PASSWORD,
    CONF_USERNAME,
    DEFAULT_FETCH_DAYS,
    DOMAIN,
    SERVICE_ATTR_DAYS,
    SERVICE_FETCH_DATA,
)
from .coordinator import SmartMeterCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS = ["sensor"]

SERVICE_SCHEMA = vol.Schema(
    {
        vol.Optional(SERVICE_ATTR_DAYS, default=DEFAULT_FETCH_DAYS): vol.All(int, vol.Range(min=1, max=1095)),
    }
)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Wiener Netze Smart Meter from a config entry."""
    # A private session (and cookie jar) per entry: accounts sharing HA's
    # client session would ride each other's SSO sessions at log.wien.
    session = async_create_clientsession(hass)
    client = WienerNetzeApiClient(
        session,
        auth_method=entry.data[CONF_AUTH_METHOD],
        keycloak_identity=entry.data.get(CONF_KEYCLOAK_IDENTITY),
        username=entry.data.get(CONF_USERNAME),
        password=entry.data.get(CONF_PASSWORD),
    )

    coordinator = SmartMeterCoordinator(hass, entry, client)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Register service if not already registered
    if not hass.services.has_service(DOMAIN, SERVICE_FETCH_DATA):

        async def handle_fetch_data(call: ServiceCall) -> ServiceResponse:
            """Handle the fetch_data service call."""
            days = call.data.get(SERVICE_ATTR_DAYS, DEFAULT_FETCH_DAYS)
            _LOGGER.info("Service call: fetching %d days of data", days)

            coordinators = list(hass.data.get(DOMAIN, {}).values())
            if not coordinators:
                raise HomeAssistantError("No Wiener Netze Smart Meter instances configured")

            results = []
            errors = []
            for coordinator in coordinators:
                try:
                    result = await coordinator.async_fetch(days)
                    results.append(result)
                except HomeAssistantError as err:
                    errors.append(str(err))

            if errors:
                raise HomeAssistantError("; ".join(errors))

            if len(results) == 1:
                return results[0]
            return {"meters": results, "success": all(result["success"] for result in results)}

        hass.services.async_register(
            DOMAIN,
            SERVICE_FETCH_DATA,
            handle_fetch_data,
            schema=SERVICE_SCHEMA,
            supports_response=SupportsResponse.OPTIONAL,
        )

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coordinator.client.close()  # the entry's private session and cookie jar

    # Remove service if no more entries
    if not hass.data.get(DOMAIN):
        hass.services.async_remove(DOMAIN, SERVICE_FETCH_DATA)

    return unload_ok
