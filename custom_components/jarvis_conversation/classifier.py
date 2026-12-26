"""Tier classifier for the Jarvis conversation agent.

Pure stdlib, no Home Assistant imports, so it can be unit-tested
outside HA (see ../../tests/test_classifier.py).

Tiers
-----
LOCAL      Home-control / status phrasing -> delegate to HA's built-in
           agent (local intents). Available to anyone in the house.
QUESTION   Harmless information request -> forward to Jarvis mailbox,
           speak the reply. No state change is permitted on this tier
           (enforced again on the Jarvis side).
ACTION     Anything that would change state outside local HA intents
           (send, buy, delete, schedule, remind, message, call, ...)
           WITHOUT the secret prefix -> refused locally, never forwarded.
ACTION_OK  Action request WITH the secret prefix -> forwarded marked
           consequential; Jarvis side parks it for phone confirmation.

Design notes
------------
- Fail closed: anything unrecognised that is not clearly a question is
  treated as ACTION (refused without prefix). A guest can therefore
  never reach Jarvis with a command, and a misheard question at worst
  gets a polite refusal.
- The prefix is compared on normalised text (lowercase, punctuation
  stripped) and must be at the START of the utterance, so it cannot be
  triggered accidentally mid-sentence. It is stripped before forwarding.
- Local detection is deliberately generous: if it looks like home
  control, HA's own intent matcher gets first crack. If HA fails to
  match, the caller may re-classify the remainder (see conversation.py:
  on local failure, questions fall through to QUESTION tier).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class Tier(Enum):
    LOCAL = "local"
    QUESTION = "question"
    ACTION = "action"          # refused (no prefix)
    ACTION_OK = "action_ok"    # forwarded, consequential


@dataclass(frozen=True)
class Classification:
    tier: Tier
    text: str            # utterance with prefix stripped (if present)
    reason: str          # short machine-readable explanation for logs


_PUNCT = re.compile(r"[^\w\s']", re.UNICODE)
_WS = re.compile(r"\s+")


def normalise(text: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace."""
    return _WS.sub(" ", _PUNCT.sub(" ", text.lower())).strip()


# --- Home-control vocabulary (LOCAL) -----------------------------------
# Verbs + device/room nouns typical of HA Assist intents. Matching is
# "verb AND noun" OR a strong standalone pattern, to avoid swallowing
# general questions that merely mention a room.
_LOCAL_VERBS = {
    "turn", "switch", "dim", "brighten", "set", "open", "close",
    "lock", "unlock", "arm", "disarm", "start", "stop", "pause",
    "resume", "play", "mute", "unmute", "increase", "decrease",
    "raise", "lower", "activate", "deactivate", "toggle",
}
_LOCAL_NOUNS = {
    "light", "lights", "lamp", "lamps", "strip", "thermostat",
    "temperature", "heating", "heat", "cooling", "fan", "tv",
    "television", "volume", "brightness", "door", "doors", "lock",
    "alarm", "scene", "movie", "vacuum", "roborock", "porch",
    "foyer", "corridor", "living", "bedroom", "kitchen", "bathroom",
    "garage", "basement", "blinds", "curtain", "curtains", "switch",
    "plug", "speaker", "soundbar", "humidity", "sensor",
}
_LOCAL_STRONG = (
    re.compile(r"\b(turn|switch) (on|off)\b"),
    re.compile(r"\bwhat'?s the temperature\b"),
    re.compile(r"\bhow (warm|cold|hot|humid) is it\b"),
    re.compile(r"\bis the .+ (on|off|open|closed|locked)\b"),
    re.compile(r"\bare the .+ (on|off|open|closed)\b"),
    re.compile(r"\b(movie time|good night|good morning)\b"),
    re.compile(r"\bwhat time is it\b"),
    re.compile(r"\bwhat'?s the time\b"),
    re.compile(r"\bwhat (day|date) is it\b"),
    re.compile(r"\bwhat('?s| is) the (day|date|weather)\b"),
    re.compile(r"\bhow'?s the weather\b"),
)

# --- Question starters (QUESTION) --------------------------------------
_QUESTION_START = re.compile(
    r"^(what|whats|what's|who|whom|whose|when|where|why|how|which|"
    r"is|are|was|were|do|does|did|can|could|will|would|should|"
    r"tell me|explain|define|meaning of)\b"
)

# --- Action vocabulary (ACTION) ----------------------------------------
# Verbs that change state in the outside world / Jarvis's systems.
_ACTION_VERBS = {
    "send", "message", "text", "email", "mail", "call", "phone",
    "buy", "order", "purchase", "pay", "transfer", "book", "reserve",
    "schedule", "remind", "reminder", "delete", "remove", "cancel",
    "create", "add", "write", "post", "publish", "share", "upload",
    "download", "install", "update", "change", "edit", "set up",
    "apply", "submit", "approve", "confirm", "invest", "sell",
    "trade", "reply", "forward", "print", "record", "note",
}
# "can you <action>" is an action, not a question.
_CAN_YOU_ACTION = re.compile(
    r"^(can|could|will|would) you (please )?"
    r"(send|message|text|email|call|buy|order|pay|book|schedule|"
    r"remind|delete|cancel|create|add|write|post|apply|submit|"
    r"invest|sell|reply|forward|print|turn|switch|set|open|close)\b"
)


def _has_prefix(norm: str, prefix_norm: str) -> str | None:
    """Return remainder if utterance starts with the prefix, else None."""
    if not prefix_norm:
        return None
    if norm == prefix_norm:
        return ""
    if norm.startswith(prefix_norm + " "):
        return norm[len(prefix_norm) + 1:].strip()
    return None


# Bare routine phrases (Google Home style, no "turn on" needed).
# Exact utterance -> rewritten local delegate text.
ROUTINE_REWRITES = {
    "movie time": "turn on movie time",
    "play tv": "turn on play tv",
    "pause tv": "turn on pause tv",
    "lights on": "turn on living room lights on",
    "lights off": "turn on living room lights off",
    "living room lights on": "turn on living room lights on",
    "living room lights off": "turn on living room lights off",
}


def classify(text: str, prefix: str = "") -> Classification:
    """Classify one utterance into a tier.

    ``prefix`` is the configured secret phrase (may be empty, in which
    case ACTION_OK is unreachable — actions are always refused).
    """
    norm = normalise(text)
    if not norm:
        return Classification(Tier.LOCAL, text, "empty")

    prefix_norm = normalise(prefix)
    remainder = _has_prefix(norm, prefix_norm)
    if remainder is not None:
        if not remainder:
            return Classification(Tier.QUESTION, remainder, "prefix-only")
        # Prefix present: the speaker is (presumably) Atharva. Still
        # route plain home control locally for speed; everything else
        # is consequential and needs phone confirmation Jarvis-side.
        if remainder in ROUTINE_REWRITES:
            return Classification(Tier.LOCAL, ROUTINE_REWRITES[remainder], "routine")
        if _looks_local(remainder):
            return Classification(Tier.LOCAL, remainder, "prefix+local")
        return Classification(Tier.ACTION_OK, remainder, "prefix")

    # Plain reminders forward without prefix (Atharva, Dec 23, 2026).
    if norm.startswith(("remind me", "set a reminder", "set reminder", "add a reminder")):
        return Classification(Tier.QUESTION, norm, "reminder")

    if norm in ROUTINE_REWRITES:
        return Classification(Tier.LOCAL, ROUTINE_REWRITES[norm], "routine")

    if _looks_local(norm):
        return Classification(Tier.LOCAL, norm, "local-vocab")

    if _CAN_YOU_ACTION.match(norm):
        return Classification(Tier.ACTION, norm, "can-you-action")

    words = set(norm.split())
    if words & _ACTION_VERBS and not _is_pure_question(norm):
        return Classification(Tier.ACTION, norm, "action-verb")

    if _QUESTION_START.match(norm) or norm.endswith("?"):
        return Classification(Tier.QUESTION, norm, "question")

    # Fail closed.
    return Classification(Tier.ACTION, norm, "unrecognised")


def _is_pure_question(norm: str) -> bool:
    """Question phrasing with no imperative action verb up front.

    e.g. "when should I sell" is advice (QUESTION); "sell my shares"
    is an action. We only treat it as pure question when it starts
    with a question word and the action verb is not the second word.
    """
    if not _QUESTION_START.match(norm):
        return False
    parts = norm.split()
    if len(parts) >= 2 and parts[1] in _ACTION_VERBS:
        return False
    return True


def _looks_local(norm: str) -> bool:
    if any(p.search(norm) for p in _LOCAL_STRONG):
        return True
    words = set(norm.split())
    return bool(words & _LOCAL_VERBS) and bool(words & _LOCAL_NOUNS)


DONE_MARKER = "__DONE__"

def ack_for(text: str, tier: str) -> str:
    t = text.lower()
    if t.startswith(("remind me", "set a reminder", "set reminder", "add a reminder")):
        return "Setting reminder."
    if tier == "consequential":
        return "On it."
    return "One moment."

def silent_timeout(text: str, tier: str) -> bool:
    return ack_for(text, tier) != "One moment."

# --- Voice transcript logging (Dec 26, 2026) ---------------------------
# Pure helpers so redaction/formatting are unit-testable outside HA.
# conversation.py emits one _LOGGER.warning line per interaction:
#   JARVIS_VOICE_LOG {json}
# Warning level so HA's system log retains it and ha-mcp ha_get_logs
# (source=system, search=JARVIS_VOICE_LOG) can read it back for the
# weekly mishearing review. The secret prefix is NEVER logged.
import json as _json
from datetime import datetime as _datetime, timezone as _timezone

VOICE_LOG_MARKER = "JARVIS_VOICE_LOG"

_FAILURE_SPEECH = (
    "sorry, i'm not aware",
    "sorry, i am not aware",
    "i can only do home controls",
    "couldn't reach jarvis",
    "didn't answer in time",
    "no device",
    "not aware of any",
)


def redact_prefix(text: str, prefix: str = "") -> str:
    """Strip the secret prefix from a transcript before logging.

    Compares on normalised text like classify(); if the utterance
    starts with the prefix, only the remainder is returned. Also
    removes any later exact occurrence, belt and braces.
    """
    prefix_norm = normalise(prefix)
    if not prefix_norm:
        return text.strip()
    remainder = _has_prefix(normalise(text), prefix_norm)
    if remainder is not None:
        return remainder
    # Prefix not at start: scrub any normalised occurrence.
    norm = normalise(text)
    if prefix_norm in norm:
        return _WS.sub(" ", norm.replace(prefix_norm, " ")).strip()
    return text.strip()


def voice_outcome(speech: str) -> str:
    """Classify spoken reply as ok/failure for the weekly review."""
    s = (speech or "").strip().lower()
    if not s:
        return "silent"
    if any(f in s for f in _FAILURE_SPEECH):
        return "failure"
    return "ok"


def format_voice_log(heard: str, tier: str, reason: str, speech: str,
                     prefix: str = "", request_id: str = "",
                     when: str = "") -> str:
    """One structured log line; heard text is prefix-redacted."""
    entry = {
        "ts": when or _datetime.now(_timezone.utc).isoformat(),
        "heard": redact_prefix(heard, prefix),
        "tier": tier,
        "reason": reason,
        "speech": (speech or "").strip(),
        "outcome": voice_outcome(speech),
    }
    if request_id:
        entry["request_id"] = request_id
    return f"{VOICE_LOG_MARKER} {_json.dumps(entry, ensure_ascii=False)}"
