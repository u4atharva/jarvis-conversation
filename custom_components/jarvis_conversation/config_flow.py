"""Config flow: mailbox URL + secret + spoken prefix.

No real secret is ever stored in the repo; Atharva types the mailbox
secret and chooses the prefix phrase in the HA UI. Both live only in
HA's .storage (config entry data).
"""

from __future__ import annotations

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector

from .const import (
    CONF_MAILBOX_SECRET,
    CONF_MAILBOX_URL,
    CONF_PREFIX,
    CONF_REPLY_TIMEOUT,
    DEFAULT_REPLY_TIMEOUT,
    DOMAIN,
)


def _schema(defaults: dict) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(
                CONF_MAILBOX_URL,
                default=defaults.get(CONF_MAILBOX_URL, ""),
            ): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.URL)
            ),
            vol.Required(
                CONF_MAILBOX_SECRET,
                default=defaults.get(CONF_MAILBOX_SECRET, ""),
            ): selector.TextSelector(
                selector.TextSelectorConfig(
                    type=selector.TextSelectorType.PASSWORD
                )
            ),
            vol.Required(
                CONF_PREFIX, default=defaults.get(CONF_PREFIX, "")
            ): selector.TextSelector(),
            vol.Optional(
                CONF_REPLY_TIMEOUT,
                default=defaults.get(CONF_REPLY_TIMEOUT, DEFAULT_REPLY_TIMEOUT),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=10, max=120, step=5, unit_of_measurement="s",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
        }
    )


class JarvisConversationConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the initial setup."""

    VERSION = 1

    async def async_step_user(self, user_input=None) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            url = user_input[CONF_MAILBOX_URL].strip().rstrip("/")
            if not url.startswith("https://"):
                errors[CONF_MAILBOX_URL] = "must_be_https"
            elif len(user_input[CONF_PREFIX].split()) < 2:
                # A one-word prefix will false-trigger; require a phrase.
                errors[CONF_PREFIX] = "prefix_too_short"
            else:
                await self.async_set_unique_id(DOMAIN)
                self._abort_if_unique_id_configured()
                user_input[CONF_MAILBOX_URL] = url
                return self.async_create_entry(
                    title="Jarvis Conversation", data=user_input
                )
        return self.async_show_form(
            step_id="user", data_schema=_schema(user_input or {}), errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(entry):
        return JarvisConversationOptionsFlow(entry)


class JarvisConversationOptionsFlow(config_entries.OptionsFlow):
    """Allow rotating secret/prefix without removing the integration."""

    def __init__(self, entry) -> None:
        self._entry = entry

    async def async_step_init(self, user_input=None) -> FlowResult:
        if user_input is not None:
            # Options override data at read time (see conversation.py).
            return self.async_create_entry(title="", data=user_input)
        current = {**self._entry.data, **self._entry.options}
        return self.async_show_form(step_id="init", data_schema=_schema(current))
