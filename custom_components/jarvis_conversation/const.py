"""Constants for the Jarvis conversation agent."""

DOMAIN = "jarvis_conversation"

CONF_MAILBOX_URL = "mailbox_url"
CONF_MAILBOX_SECRET = "mailbox_secret"
CONF_PREFIX = "prefix"
CONF_REPLY_TIMEOUT = "reply_timeout"

DEFAULT_REPLY_TIMEOUT = 45  # seconds to wait for a Jarvis reply
DEFAULT_AGENT_ID = "conversation.home_assistant"  # HA built-in agent

# Public repo holding component files (no secrets). Parent fills real repo.
GITHUB_RAW_BASE = "https://raw.githubusercontent.com/u4atharva/jarvis-conversation/main/custom_components/jarvis_conversation"
