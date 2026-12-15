"""Send a plain text message with the Telegram Bot API (one HTTPS call, no library).

The bot token is part of the URL, so errors are rewritten: nothing that leaves this
module (exceptions, logs, database) contains the URL or the token.
"""

import logging

import httpx

# httpx logs every request URL at INFO, and Telegram's URL contains the token.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

API ="https://api.telegram.org"
TIMEOUT_SECONDS = 20
MAX_LENGTH = 4096


class TelegramError(Exception):
    def __init__(self, safe_message: str):
        super().__init__(safe_message)
        self.safe_message = safe_message


class TelegramNotConfigured(TelegramError):
    def __init__(self):
        super().__init__("Telegram no está configurado (faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID)")


class TelegramSender:
    def __init__(self, token: str | None, chat_id: str | None, transport: httpx.BaseTransport | None = None):
        self._token = token or ""
        self._chat_id = chat_id or ""
        self._transport = transport

    def __repr__(self) -> str:
        return f"TelegramSender(configured={self.configured})"

    @property
    def configured(self) -> bool:
        return bool(self._token and self._chat_id)

    def __call__(self, text: str) -> None:
        if not self.configured:
            raise TelegramNotConfigured()
        try:
            with httpx.Client(timeout=TIMEOUT_SECONDS, transport=self._transport) as client:
                response = client.post(
                    f"{API}/bot{self._token}/sendMessage",
                    json={"chat_id": self._chat_id, "text": text[:MAX_LENGTH], "disable_web_page_preview": False},
                )
        except httpx.HTTPError as exc:
            raise TelegramError(f"No se pudo conectar con Telegram ({type(exc).__name__})") from None
        if response.status_code != 200:
            raise TelegramError(f"Telegram respondió {response.status_code}{_description(response)}")


def _description(response: httpx.Response) -> str:
    """Telegram's own error text (e.g. 'chat not found'); it never contains the token."""
    try:
        description = str(response.json().get("description", ""))[:200]
    except ValueError:
        return ""
    return f": {description}" if description else ""
