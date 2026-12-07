"""Instagram Graph API oficial (gratuita): container → status FINISHED → media_publish, insights e renovação do token.

Usa o fluxo "Instagram API com login do Instagram" (host graph.instagram.com), que dispensa servidor próprio.
Para o fluxo antigo via Página do Facebook, defina IG_API_HOST=graph.facebook.com."""
from __future__ import annotations

import logging
import os
import time
from typing import Callable

import httpx

log = logging.getLogger(__name__)

REEL_METRICS = ("views", "reach", "likes", "comments", "saved", "shares", "total_interactions", "ig_reels_avg_watch_time")
FEED_METRICS = ("views", "reach", "likes", "comments", "saved", "shares", "total_interactions")


class GraphError(RuntimeError):
    def __init__(self, msg: str, code: int | None = None, transient: bool = False):
        super().__init__(msg)
        self.code, self.transient = code, transient


class Instagram:
    def __init__(self, token: str | None = None, user_id: str | None = None, transport: httpx.BaseTransport | None = None,
                 sleep: Callable[[float], None] = time.sleep):
        self.host = os.getenv("IG_API_HOST", "graph.instagram.com").strip() or "graph.instagram.com"
        self.version = os.getenv("IG_API_VERSION", "v23.0").strip() or "v23.0"
        self.token = token if token is not None else os.getenv("IG_ACCESS_TOKEN", "").strip()
        self.user_id = user_id if user_id is not None else os.getenv("IG_USER_ID", "").strip()
        self.client = httpx.Client(timeout=httpx.Timeout(60, connect=15), transport=transport)
        self.sleep = sleep

    @property
    def configured(self) -> bool:
        return bool(self.token and self.user_id)

    @property
    def base(self) -> str:
        return f"https://{self.host}/{self.version}"

    def _req(self, method: str, path: str, **params) -> dict:
        params = {k: v for k, v in params.items() if v is not None}
        params["access_token"] = self.token
        url = path if path.startswith("http") else f"{self.base}/{path.lstrip('/')}"
        for attempt in range(4):
            try:
                r = self.client.request(method, url, params=params if method == "GET" else None,
                                        data=params if method != "GET" else None)
            except httpx.TransportError as exc:
                if attempt == 3:
                    raise GraphError(f"rede: {exc}", transient=True) from exc
                self.sleep(5 * (attempt + 1))
                continue
            body = r.json() if "json" in r.headers.get("content-type", "") else {"error": {"message": r.text[:300]}}
            if "error" not in body:
                return body
            err = body["error"]
            code = err.get("code")
            transient = bool(err.get("is_transient")) or code in (1, 2, 4, 17, 32, 341, 613) or r.status_code >= 500
            if transient and attempt < 3:
                self.sleep(10 * (attempt + 1))
                continue
            raise GraphError(f"{err.get('type', 'Erro')} {code}: {err.get('message')} "
                             f"{err.get('error_user_msg', '')}".strip(), code=code, transient=transient)
        raise GraphError("tentativas esgotadas", transient=True)

    # ------------------------------------------------------------ publicação
    def publishing_quota(self) -> tuple[int, int]:
        """(usadas nas últimas 24 h, limite). A Meta informa o limite em tempo de execução."""
        data = self._req("GET", f"{self.user_id}/content_publishing_limit", fields="quota_usage,config")["data"]
        row = data[0] if data else {}
        return int(row.get("quota_usage", 0)), int((row.get("config") or {}).get("quota_total", 50))

    def image_container(self, url: str, carousel_item: bool = False, caption: str | None = None) -> str:
        return self._req("POST", f"{self.user_id}/media", image_url=url,
                         is_carousel_item="true" if carousel_item else None, caption=caption)["id"]

    def carousel_container(self, children: list[str], caption: str) -> str:
        return self._req("POST", f"{self.user_id}/media", media_type="CAROUSEL", children=",".join(children), caption=caption)["id"]

    def reel_container(self, video_url: str, caption: str, cover_url: str | None = None) -> str:
        return self._req("POST", f"{self.user_id}/media", media_type="REELS", video_url=video_url, caption=caption,
                         cover_url=cover_url, share_to_feed="true")["id"]

    def wait_ready(self, container_id: str, timeout_s: float = 900, every_s: float = 10) -> None:
        waited = 0.0
        while True:
            st = self._req("GET", container_id, fields="status_code,status")
            code = st.get("status_code")
            if code in ("FINISHED", "PUBLISHED"):
                return
            if code in ("ERROR", "EXPIRED"):
                raise GraphError(f"container {container_id}: {code} {st.get('status', '')}")
            if waited >= timeout_s:
                raise GraphError(f"container {container_id} não ficou pronto em {timeout_s:.0f} s (último: {code})", transient=True)
            self.sleep(every_s)
            waited += every_s

    def publish(self, container_id: str) -> str:
        return self._req("POST", f"{self.user_id}/media_publish", creation_id=container_id)["id"]

    def permalink(self, media_id: str) -> str:
        return self._req("GET", media_id, fields="permalink").get("permalink", "")

    # ------------------------------------------------------------ métricas
    def insights(self, media_id: str, is_reel: bool) -> dict:
        """Lê as métricas disponíveis. Se a Meta recusar uma métrica do lote, cai para leitura uma a uma."""
        metrics = REEL_METRICS if is_reel else FEED_METRICS
        try:
            data = self._req("GET", f"{media_id}/insights", metric=",".join(metrics))["data"]
            return {d["name"]: (d.get("values") or [{}])[0].get("value", d.get("total_value", {}).get("value")) for d in data}
        except GraphError as exc:
            log.info("insights em lote recusado (%s); lendo uma a uma", exc)
        out = {}
        for m in metrics:
            try:
                d = self._req("GET", f"{media_id}/insights", metric=m)["data"][0]
                out[m] = (d.get("values") or [{}])[0].get("value", d.get("total_value", {}).get("value"))
            except GraphError:
                continue
        return out

    # ------------------------------------------------------------ token
    def refresh_token(self) -> tuple[str, int]:
        """Renova o token de longa duração (60 dias). Devolve (novo_token, expira_em_segundos)."""
        if self.host == "graph.instagram.com":
            r = self._req("GET", "https://graph.instagram.com/refresh_access_token", grant_type="ig_refresh_token")
        else:
            r = self._req("GET", "oauth/access_token", grant_type="fb_exchange_token",
                          client_id=os.getenv("META_APP_ID", ""), client_secret=os.getenv("META_APP_SECRET", ""),
                          fb_exchange_token=self.token)
        return r["access_token"], int(r.get("expires_in", 5_184_000))

    def me(self) -> dict:
        return self._req("GET", "me", fields="user_id,username,account_type,media_count" if self.host == "graph.instagram.com"
                         else "id,name")
