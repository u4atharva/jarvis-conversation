import sys, pathlib
sys.path.insert(0, "custom_components/jarvis_conversation")
from classifier import classify, Tier
from classifier import ack_for as _ack_for, DONE_MARKER, silent_timeout

def test_reminder_forward():
    c = classify("remind me to test today at 3 p m", "")
    assert c.tier == Tier.QUESTION and c.reason == "reminder"
def test_action_refused():
    assert classify("send a message to apoorva", "").tier == Tier.ACTION
def test_routine_local():
    assert classify("movie time", "").tier == Tier.LOCAL
def test_ack():
    assert _ack_for("remind me to x", "question") == "Setting reminder."
    assert _ack_for("do x", "consequential") == "On it."
    assert DONE_MARKER == "__DONE__"
if __name__ == "__main__":
    for n,f in list(globals().items()):
        if n.startswith("test_"): f(); print("PASS",n)

from classifier import format_voice_log, redact_prefix, voice_outcome
import json as _json
def test_redact_prefix_start():
    assert redact_prefix("open sesame turn off tv", "open sesame") == "turn off tv"
def test_redact_prefix_mid():
    assert "sesame" not in redact_prefix("please open sesame now", "open sesame")
def test_redact_no_prefix():
    assert redact_prefix("turn off tv", "") == "turn off tv"
def test_outcome_failure():
    assert voice_outcome("Sorry, I'm not aware of any device called TV") == "failure"
    assert voice_outcome("Turned off the switch") == "ok"
    assert voice_outcome("") == "silent"
def test_format_voice_log():
    line = format_voice_log("open sesame turn off siri strip", "local", "local-vocab",
                            "Sorry, I'm not aware of any area called Siri strip",
                            prefix="open sesame", when="2026-12-26T00:00:00+00:00")
    assert line.startswith("JARVIS_VOICE_LOG ")
    entry = _json.loads(line.split(" ", 1)[1])
    assert entry["heard"] == "turn off siri strip"
    assert entry["outcome"] == "failure" and entry["tier"] == "local"
    assert "sesame" not in line
