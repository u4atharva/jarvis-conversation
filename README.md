# Tiered Jarvis conversation agent — architecture

Built Dec 22, 2026 (not deployed). Atharva approved the tiered design:
harmless questions forward freely; actions need secret prefix + phone
confirmation; Apoorva/guests stay on local HA control.

```
Echo Dot (EchoMuse, "Hey Jarvis", Whisper/Piper local)
  -> HA Assist pipeline -> JarvisConversationEntity (this package)
       classifier.py decides the tier:
       LOCAL      -> delegate conversation.home_assistant (built-in
                     intents); on NO_INTENT_MATCH, question-shaped
                     text falls through to QUESTION, else refusal
       QUESTION   -> POST /voice {tier:question} -> ack "One moment."
                     -> background poll GET /reply -> tts.speak to Dot
       ACTION     -> spoken refusal, never leaves the house
       ACTION_OK  -> POST /voice {tier:consequential} (prefix seen,
                     stripped) -> ack + background poll -> tts.speak
  -> jarvis-alexa Worker mailbox (DO, same slot as Alexa commands)
  -> jarvis-voice-mailbox hook (5 s poll) wakes Jarvis
       question: answer only, POST /reply, Dot speaks it
       consequential: park, phone confirmation in chat, then act
```

## Files

- `custom_components/jarvis_conversation/` — HA integration
  (config flow: mailbox URL/secret/prefix/timeout; no secret in repo)
  - `classifier.py` — pure-stdlib tier classifier, unit-tested
  - `conversation.py` — ConversationEntity (`_async_handle_message`,
    HA 2025+/2026.11 API per contributors.home-assistant.io)
- `worker/worker.js` — full replacement Worker: existing Alexa
  verification/mailbox unchanged + `POST /voice`, `POST /reply`,
  `GET /reply?id=` (Bearer MAILBOX_SECRET, fail-closed)
- `worker/test_voice_endpoints.mjs` — 20 checks, DO + KV fallback
- `tests/test_classifier.py` — 26 cases
- `HOOK-CHANGES.md` — Jarvis-side script + prompt changes (pending)
- `INSTALL.md` — Atharva steps + rollback per step

## Security model

No voice ID exists in HA/Whisper. Defence in depth instead:
1. Classifier fail-closed: unrecognised = ACTION = refused.
2. Prefix must start the utterance (normalised match), ≥2 words,
   configured in HA UI, stored only in HA .storage.
3. Worker endpoints Bearer-authenticated, fail closed if unset.
4. Jarvis side re-checks tier; question tier is answer-only even if
   HA misclassifies; consequential needs phone confirmation — a
   spoken "yes" at the Dot never confirms.
5. Alarm exclusion absolute on all tiers (existing hook rule).

Residual risk: overheard prefix lets someone *park* actions and ask
questions as Atharva; execution still needs his phone. Rotate prefix
in integration options if needed.


Update Dec 22, 2026 (live test): forwarding acks immediately and
speaks the mailbox reply in background via tts.speak to
media_player.living_room_voice_assistant (pipeline dies ~30 s).
Pipeline "Prefer handling commands locally" must be OFF (double
handling appended refusal after local success); code repeat guard
added as belt-and-braces.

## Self-update (0.2.0)
Public GitHub repo holds component files only — no secrets (mailbox secret + prefix live in HA config entry). Service `jarvis_conversation.update_files` (optional `force: true`) fetches manifest, compares version, downloads all files, validates (HTTP 200, Python compile, JSON parse) before writing anything, atomic-replaces, then restarts HA. Any failure writes nothing and creates a persistent notification. Triggered only by Jarvis via ha-mcp service call.
