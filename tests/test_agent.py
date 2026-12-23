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
