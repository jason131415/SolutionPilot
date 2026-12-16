"""IM notification channel (Sprint 27 D1).

Sends notifications to an IM group via a custom-bot webhook URL configured in
`FEISHU_WEBHOOK_URL` (empty => channel disabled). Delivery is best-effort:
network failures never raise into the caller, they are logged and swallowed.
"""

import json
import logging
import urllib.error
import urllib.request

from app.core.config import get_settings

logger = logging.getLogger(__name__)

WEBHOOK_TIMEOUT_SECONDS = 2


def feishu_webhook_enabled() -> bool:
    return bool(get_settings().feishu_webhook_url)


def send_feishu_message(text: str) -> bool:
    """POST a plain-text card message to the Feishu custom-bot webhook.

    Returns True when the channel is disabled (nothing to do, treated as
    success) or the webhook accepted the payload; False on any delivery error.
    """
    settings = get_settings()
    url = settings.feishu_webhook_url
    if not url:
        return True
    payload = {
        "msg_type": "text",
        "content": {"text": text},
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    # Do NOT route the webhook call through the LLM outbound proxy
    # (HTTP(S)_PROXY is set in the container for LLM traffic). The IM webhook
    # is reached directly — host.docker.internal / LAN / public endpoints.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=WEBHOOK_TIMEOUT_SECONDS) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            if resp.status != 200:
                logger.warning("feishu webhook HTTP %s: %s", resp.status, body[:200])
                return False
            return True
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        logger.warning("feishu webhook delivery failed: %s", exc)
        return False
