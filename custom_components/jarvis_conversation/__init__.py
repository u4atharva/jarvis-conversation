"""Jarvis tiered conversation agent.

Receives every Assist utterance, classifies it (classifier.py), and:
- LOCAL     -> delegates to HA's built-in agent (local intents)
- QUESTION  -> forwards to the Jarvis mailbox, speaks the reply
- ACTION    -> refused locally (no secret prefix), never forwarded
- ACTION_OK -> forwarded marked consequential (prefix present);
               Jarvis side parks it for phone confirmation
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN, GITHUB_RAW_BASE
from .updater import async_update_files

PLATFORMS = [Platform.CONVERSATION]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if not hass.services.has_service(DOMAIN, "update_files"):
        async def _update(call: ServiceCall) -> None:
            await async_update_files(hass, GITHUB_RAW_BASE, bool(call.data.get("force", False)))
        hass.services.async_register(
            DOMAIN, "update_files", _update,
            schema=vol.Schema({vol.Optional("force", default=False): cv.boolean}),
        )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
