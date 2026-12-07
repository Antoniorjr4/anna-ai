"""Cliente mínimo da Bot API do Telegram (gratuita). Só conversa com o dono (TELEGRAM_OWNER_CHAT_ID)."""
from __future__ import annotations

import json
import logging
import os
from contextlib import ExitStack
from pathlib import Path

import httpx

log = logging.getLogger(__name__)
API = "https://api.telegram.org"


class TelegramError(RuntimeError):
    pass


class Telegram:
    def __init__(self, token: str | None = None, chat_id: str | None = None, transport: httpx.BaseTransport | None = None,
                 relay: str | None = None):
        self.token = token if token is not None else os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        # relay da Cloudflare (webhook): só vale para o bot configurado pelo ambiente, nunca para um token passado à mão
        self.relay = (relay if relay is not None else
                      (os.getenv("TG_RELAY_URL", "") if token is None else "")).strip().rstrip("/")
        self.chat_id = chat_id if chat_id is not None else os.getenv("TELEGRAM_OWNER_CHAT_ID", "").strip()
        self.client = httpx.Client(timeout=httpx.Timeout(60, connect=15), transport=transport)

    @property
    def configured(self) -> bool:
        return bool(self.token and self.chat_id)

    def call(self, method: str, data: dict | None = None, files: dict | None = None, timeout: float | None = None) -> dict | list:
        if not self.token:
            raise TelegramError("TELEGRAM_BOT_TOKEN ausente no .env")
        payload = {k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v)
                   for k, v in (data or {}).items() if v is not None}
        r = self.client.post(f"{API}/bot{self.token}/{method}", data=payload, files=files,
                             timeout=timeout or self.client.timeout)
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {"ok": False, "description": r.text[:300]}
        if not body.get("ok"):
            raise TelegramError(f"{method}: {body.get('description')}")
        return body["result"]

    # -------- envio
    def send_text(self, text: str, buttons: list[list[tuple[str, str]]] | None = None, reply_to: int | None = None,
                  force_reply: bool = False) -> int:
        markup = None
        if buttons:
            markup = {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in buttons]}
        elif force_reply:
            markup = {"force_reply": True, "input_field_placeholder": "Descreva o ajuste…"}
        out = []
        chunks = _chunks(text, 4000)  # limite de 4096 caracteres por mensagem
        for i, chunk in enumerate(chunks):
            res = self.call("sendMessage", {"chat_id": self.chat_id, "text": chunk, "disable_web_page_preview": "true",
                                            "reply_to_message_id": reply_to if i == 0 else None,
                                            "reply_markup": markup if i == len(chunks) - 1 else None})
            out.append(res["message_id"])
        return out[-1]

    def send_video(self, path: Path, caption: str = "") -> int:
        with path.open("rb") as f:
            res = self.call("sendVideo", {"chat_id": self.chat_id, "caption": caption[:1024], "supports_streaming": "true",
                                          "width": 1080, "height": 1920}, files={"video": (path.name, f, "video/mp4")}, timeout=300)
        return res["message_id"]

    def send_photo(self, path: Path, caption: str = "") -> int:
        with path.open("rb") as f:
            res = self.call("sendPhoto", {"chat_id": self.chat_id, "caption": caption[:1024]},
                            files={"photo": (path.name, f, "image/jpeg")}, timeout=120)
        return res["message_id"]

    def send_album(self, paths: list[Path], caption: str = "") -> list[int]:
        ids = []
        for start in range(0, len(paths), 10):  # máximo de 10 por álbum
            group = paths[start:start + 10]
            with ExitStack() as stack:
                files = {f"f{i}": (p.name, stack.enter_context(p.open("rb")), "image/jpeg") for i, p in enumerate(group)}
                media = [{"type": "photo", "media": f"attach://f{i}", **({"caption": caption[:1024]} if i == 0 and start == 0 else {})}
                         for i in range(len(group))]
                res = self.call("sendMediaGroup", {"chat_id": self.chat_id, "media": media}, files=files, timeout=300)
            ids += [m["message_id"] for m in res]
        return ids

    def send_document(self, path: Path, caption: str = "") -> int:
        with path.open("rb") as f:
            res = self.call("sendDocument", {"chat_id": self.chat_id, "caption": caption[:1024]},
                            files={"document": (path.name, f)}, timeout=300)
        return res["message_id"]

    def edit_buttons(self, message_id: int, buttons: list[list[tuple[str, str]]] | None) -> None:
        markup = {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in buttons]} if buttons else {"inline_keyboard": []}
        try:
            self.call("editMessageReplyMarkup", {"chat_id": self.chat_id, "message_id": message_id, "reply_markup": markup})
        except TelegramError as exc:  # mensagem antiga demais/sem mudança: não é fatal
            log.debug("editMessageReplyMarkup: %s", exc)

    def answer(self, callback_id: str, text: str = "") -> None:
        try:
            self.call("answerCallbackQuery", {"callback_query_id": callback_id, "text": text[:190]})
        except TelegramError as exc:
            log.debug("answerCallbackQuery: %s", exc)

    # -------- leitura
    def updates(self, offset: int | None, timeout: int = 0) -> list[dict]:
        """Com o relay da Cloudflare (webhook), os cliques ficam guardados lá; sem ele, getUpdates direto."""
        relay = self.relay
        if relay:
            r = self.client.get(f"{relay}/updates", params={"offset": offset} if offset else None,
                                headers={"Authorization": f"Bearer {os.getenv('RELAY_SECRET', '').strip()}"})
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            if not body.get("ok"):
                raise TelegramError(f"relay: HTTP {r.status_code} {r.text[:200]}")
            return body["result"]
        return self.call("getUpdates", {"offset": offset, "timeout": timeout,
                                        "allowed_updates": ["message", "callback_query"]}, timeout=timeout + 30)

    def is_owner(self, update: dict) -> bool:
        msg = update.get("message") or (update.get("callback_query") or {}).get("message") or {}
        chat = str((msg.get("chat") or {}).get("id", ""))
        return bool(self.chat_id) and chat == self.chat_id


def _chunks(text: str, size: int) -> list[str]:
    text = text or "—"
    return [text[i:i + size] for i in range(0, len(text), size)]
