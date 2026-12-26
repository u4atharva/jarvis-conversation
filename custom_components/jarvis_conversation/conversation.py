"""Conversation entity: tiered routing between local HA and Jarvis."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Literal

from homeassistant.components import conversation
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import MATCH_ALL
from homeassistant.core import HomeAssistant
from homeassistant.helpers import intent
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .classifier import (
    ack_for as _ack_for,
    silent_timeout,
    DONE_MARKER,
    Tier,
    classify,
    format_voice_log,
)
from .const import (
    CONF_MAILBOX_SECRET,
    CONF_MAILBOX_URL,
    CONF_PREFIX,
    CONF_REPLY_TIMEOUT,
    DEFAULT_AGENT_ID,
    DEFAULT_REPLY_TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)

REFUSAL = "I can only do home controls from here."
TIMEOUT_SPEECH = "Jarvis didn't answer in time. Try again in a moment."
ERROR_SPEECH = "I couldn't reach Jarvis just now."
ACK_SPEECH = "One moment."
# Verified live Dec 22, 2026: tts.speak to the Dot media player works
# even after the Assist pipeline run has ended.
TTS_ENTITY = "tts.google_translate_en_com"
DOT_MEDIA_PLAYER = "media_player.living_room_voice_assistant"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([JarvisConversationEntity(entry)])


class JarvisConversationEntity(conversation.ConversationEntity):
    """Tiered agent. See classifier.py for the tier rules."""

    _attr_has_entity_name = True
    _attr_name = "Jarvis"
    _attr_supported_features = conversation.ConversationEntityFeature.CONTROL

    def __init__(self, entry: ConfigEntry) -> None:
        self.entry = entry
        self._attr_unique_id = entry.entry_id
        self._recent_local: tuple[str, float, str] | None = None

    @property
    def supported_languages(self) -> list[str] | Literal["*"]:
        return MATCH_ALL

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        conversation.async_set_agent(self.hass, self.entry, self)

    async def async_will_remove_from_hass(self) -> None:
        conversation.async_unset_agent(self.hass, self.entry)
        await super().async_will_remove_from_hass()

    # -- config helpers -------------------------------------------------
    def _cfg(self, key: str, default=None):
        return self.entry.options.get(key, self.entry.data.get(key, default))

    # -- main entry -----------------------------------------------------
    async def _async_handle_message(
        self,
        user_input: conversation.ConversationInput,
        chat_log: conversation.ChatLog,
    ) -> conversation.ConversationResult:
        result = classify(user_input.text, self._cfg(CONF_PREFIX, ""))
        _LOGGER.debug(
            "jarvis_conversation tier=%s reason=%s", result.tier, result.reason
        )

        if result.tier is Tier.LOCAL:
            # Double-handling guard (live bug Dec 22, 2026): with pipeline
            # "Prefer handling commands locally" ON, the pipeline can run
            # the local intent AND still invoke this agent; the repeat
            # delegate then returns NO_INTENT_MATCH (already on) and we
            # appended REFUSAL after the success speech. If the same
            # utterance succeeded seconds ago, replay that speech only.
            if self._recent_local is not None:
                prev_text, prev_at, prev_speech = self._recent_local
                if (
                    prev_text == result.text.strip().lower()
                    and time.monotonic() - prev_at < 15
                ):
                    self._log_voice(user_input.text, "local-replay", result.reason, prev_speech)
                    return self._finish(user_input, chat_log, prev_speech)
            local = await self._delegate_local(user_input, result.text)
            if local is not None:
                self._recent_local = (
                    result.text.strip().lower(),
                    time.monotonic(),
                    local,
                )
                self._log_voice(user_input.text, result.tier.value, result.reason, local)
                return self._finish(user_input, chat_log, local)
            # Local intents didn't match. A question-shaped utterance
            # may still be forwarded; anything else stays refused.
            retry = classify(result.text, "")  # no prefix: fail closed
            if retry.tier is Tier.QUESTION:
                speech = await self._forward(user_input, retry.text, "question")
                self._log_voice(user_input.text, "question", retry.reason, speech)
                return self._finish(user_input, chat_log, speech)
            self._log_voice(user_input.text, "local-unmatched", result.reason, REFUSAL)
            return self._finish(user_input, chat_log, REFUSAL)

        if result.tier is Tier.ACTION:
            self._log_voice(user_input.text, result.tier.value, result.reason, REFUSAL)
            return self._finish(user_input, chat_log, REFUSAL)

        tier_name = "question" if result.tier is Tier.QUESTION else "consequential"
        speech = await self._forward(user_input, result.text, tier_name)
        self._log_voice(user_input.text, result.tier.value, result.reason, speech)
        return self._finish(user_input, chat_log, speech)

    def _log_voice(self, heard: str, tier: str, reason: str, speech: str,
                   request_id: str = "") -> None:
        # One structured line per interaction for the weekly
        # mishearing review; prefix redacted inside format_voice_log.
        try:
            _LOGGER.warning(
                "%s",
                format_voice_log(
                    heard, tier, reason, speech,
                    prefix=self._cfg(CONF_PREFIX, ""),
                    request_id=request_id,
                ),
            )
        except Exception:  # noqa: BLE001 - logging must never break voice
            _LOGGER.exception("voice log failed")

    def _finish(self, user_input, chat_log, speech: str):
        # Sole-speech result: async_get_result_from_chat_log uses the
        # last assistant content, but building the result directly
        # guarantees nothing already in the chat log (e.g. pipeline
        # local-preference content) can leak into spoken output.
        chat_log.async_add_assistant_content_without_tools(
            conversation.AssistantContent(
                agent_id=user_input.agent_id, content=speech
            )
        )
        response = intent.IntentResponse(language=user_input.language)
        response.async_set_speech(speech)
        return conversation.ConversationResult(
            response=response,
            conversation_id=chat_log.conversation_id,
            continue_conversation=False,
        )

    # -- local delegation ------------------------------------------------
    async def _delegate_local(self, user_input, text: str) -> str | None:
        """Run HA's built-in agent; return speech or None if unmatched."""
        try:
            result = await conversation.async_converse(
                self.hass,
                text=text,
                conversation_id=None,  # avoid chat-log recursion
                context=user_input.context,
                language=user_input.language,
                agent_id=DEFAULT_AGENT_ID,
                device_id=user_input.device_id,
            )
        except Exception:  # noqa: BLE001 - never break Assist on delegate
            _LOGGER.exception("local delegate failed")
            return None
        response = result.response
        # IntentResponse error code NO_INTENT_MATCH means "not local".
        if response.error_code is intent.IntentResponseErrorCode.NO_INTENT_MATCH:
            return None
        speech = response.speech.get("plain", {}).get("speech") if response.speech else None
        return speech or "Done."

    # -- mailbox forwarding ----------------------------------------------
    async def _forward(self, user_input, text: str, tier: str) -> str:
        """POST to mailbox, ack immediately, speak reply in background.

        Live test Dec 22, 2026: the EchoMuse satellite pipeline dies at
        ~30 s while the mailbox reply arrives later, so blocking here
        meant silence. Now the pipeline returns ACK_SPEECH within the
        POST time (<10 s) and a background task polls for the reply
        (up to reply_timeout) and speaks it via tts.speak to the Dot.
        """
        base = (self._cfg(CONF_MAILBOX_URL, "") or "").rstrip("/")
        secret = self._cfg(CONF_MAILBOX_SECRET, "")
        timeout = max(
            float(self._cfg(CONF_REPLY_TIMEOUT, DEFAULT_REPLY_TIMEOUT)), 180.0
        )
        if not base or not secret:
            return ERROR_SPEECH

        request_id = uuid.uuid4().hex
        headers = {"Authorization": f"Bearer {secret}"}
        session = async_get_clientsession(self.hass)
        payload = {
            "text": text,
            "tier": tier,  # "question" | "consequential"
            "request_id": request_id,
            "source": "echomuse",
            "device_id": user_input.device_id,
            "language": user_input.language,
        }
        try:
            async with session.post(
                f"{base}/voice", json=payload, headers=headers,
                timeout=10,
            ) as resp:
                if resp.status not in (200, 202):
                    _LOGGER.warning("mailbox POST /voice -> %s", resp.status)
                    return ERROR_SPEECH
        except Exception:  # noqa: BLE001
            _LOGGER.exception("mailbox POST failed")
            return ERROR_SPEECH

        coro = self._poll_and_speak(base, headers, request_id, timeout, silent_timeout=silent_timeout(text, tier), heard=text, tier=tier)
        create_bg = getattr(self.hass, "async_create_background_task", None)
        if create_bg is not None:
            create_bg(coro, name=f"jarvis_reply_{request_id[:8]}")
        else:
            asyncio.create_task(coro)
        return _ack_for(text, tier)

    async def _poll_and_speak(
        self, base: str, headers: dict, request_id: str, timeout: float, silent_timeout: bool = False, heard: str = "", tier: str = ""
    ) -> None:
        session = async_get_clientsession(self.hass)
        deadline = time.monotonic() + timeout
        speech = "" if silent_timeout else TIMEOUT_SPEECH
        while time.monotonic() < deadline:
            await asyncio.sleep(2)
            try:
                async with session.get(
                    f"{base}/reply",
                    params={"id": request_id},
                    headers=headers,
                    timeout=10,
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        reply = (data.get("reply") or "").strip()
                        if reply:
                            speech = "" if reply == DONE_MARKER else reply
                            break
                    elif resp.status not in (404, 202):
                        _LOGGER.warning("mailbox GET /reply -> %s", resp.status)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("mailbox poll failed")
        self._log_voice(heard, tier or "forwarded", "final-reply", speech,
                        request_id=request_id)
        if not speech:
            return
        try:
            await self.hass.services.async_call(
                "tts",
                "speak",
                {
                    "entity_id": TTS_ENTITY,
                    "media_player_entity_id": DOT_MEDIA_PLAYER,
                    "message": speech,
                },
                blocking=False,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.exception("tts.speak to Dot failed")
