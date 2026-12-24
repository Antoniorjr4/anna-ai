"""Instagram Graph API oficial (gratuita): container → status FINISHED → media_publish, insights e renovação do token.

Aceita os dois formatos de token que o painel da Meta entrega: IGAA… (graph.instagram.com) e EAA… (graph.facebook.com).
O endereço é escolhido pelo próprio token (host_for)."""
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


def host_for(token: str) -> str:
    """O painel da Meta pode entregar token do Instagram (IGAA…/IGQ…, host graph.instagram.com) ou do Facebook
    (EAA…, host graph.facebook.com). O endereço sai do próprio token; IG_API_HOST só vale para token de outro formato."""
    if token.startswith("EAA"):
        return "graph.facebook.com"
    if token.startswith("IG"):
        return "graph.instagram.com"
    return os.getenv("IG_API_HOST", "graph.instagram.com").strip() or "graph.instagram.com"


class Instagram:
    def __init__(self, token: str | None = None, user_id: str | None = None, transport: httpx.BaseTransport | None = None,
                 sleep: Callable[[float], None] = time.sleep):
        self.version = os.getenv("IG_API_VERSION", "v23.0").strip() or "v23.0"
        self.token = token if token is not None else os.getenv("IG_ACCESS_TOKEN", "").strip()
        self.host = host_for(self.token)
        self.user_id = user_id if user_id is not None else os.getenv("IG_USER_ID", "").strip()
        self.client = httpx.Client(timeout=httpx.Timeout(60, connect=15), transport=transport)
        self.sleep = sleep

    @property
    def configured(self) -> bool:
        return bool(self.token and self.user_id)

    @property
    def base(self) -> str:
        return f"https://{self.host}/{self.version}"

    def _req(self, method: str, path: str, _token: str | None = None, _headers: dict | None = None, **params) -> dict:
        params = {k: v for k, v in params.items() if v is not None}
        if _headers is None:
            params["access_token"] = _token or self.token
        url = path if path.startswith("http") else f"{self.base}/{path.lstrip('/')}"
        for attempt in range(4):
            try:
                r = self.client.request(method, url, params=params if method == "GET" else None,
                                        data=params if method != "GET" else None, headers=_headers)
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

    # ------------------------------------------------------------ Facebook (Página ligada à conta)
    def facebook_page(self) -> dict | None:
        """A Página do Facebook ligada a esta conta do Instagram, com o token dela. None se o token não tiver as
        permissões de Página (pages_show_list, pages_manage_posts, pages_read_engagement)."""
        if self.host != "graph.facebook.com":
            return None
        if not hasattr(self, "_fb_page"):
            try:
                pages = self._req("GET", "me/accounts", fields="id,name,access_token,instagram_business_account").get("data", [])
            except GraphError:
                pages = []
            self._fb_page = next((p for p in pages if (p.get("instagram_business_account") or {}).get("id") == self.user_id),
                                 pages[0] if len(pages) == 1 else None)
        return self._fb_page if self._fb_page and self._fb_page.get("access_token") else None

    def facebook_reel(self, video_url: str, description: str, timeout_s: float = 600) -> str:
        """Publica o mesmo vídeo como Reel da Página: start → upload por URL → espera o upload → finish."""
        page = self.facebook_page()
        if not page:
            raise GraphError("sem permissão de Página do Facebook no token")
        tok = page["access_token"]
        vid = self._req("POST", f"{page['id']}/video_reels", _token=tok, upload_phase="start")["video_id"]
        self._req("POST", f"https://rupload.facebook.com/video-upload/{self.version}/{vid}",
                  _headers={"Authorization": f"OAuth {tok}", "file_url": video_url})
        waited = 0.0
        while waited < timeout_s:
            st = (self._req("GET", vid, _token=tok, fields="status").get("status") or {}).get("uploading_phase") or {}
            if st.get("status") == "complete":
                break
            if st.get("status") == "error":
                raise GraphError(f"Facebook recusou o vídeo: {st}")
            self.sleep(10)
            waited += 10
        self._req("POST", f"{page['id']}/video_reels", _token=tok, upload_phase="finish", video_id=vid,
                  video_state="PUBLISHED", description=description)
        return vid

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
            app_id, secret = os.getenv("META_APP_ID", "").strip(), os.getenv("META_APP_SECRET", "").strip()
            if not (app_id and secret):
                raise GraphError("token do Facebook (EAA…) só renova com META_APP_ID e META_APP_SECRET no cofre")
            r = self._req("GET", "oauth/access_token", grant_type="fb_exchange_token",
                          client_id=app_id, client_secret=secret, fb_exchange_token=self.token)
        return r["access_token"], int(r.get("expires_in", 5_184_000))

    def token_expiry(self) -> dict:
        """Validade do token (só para token do Facebook, que exige o app token = META_APP_ID|META_APP_SECRET)."""
        app_id, secret = os.getenv("META_APP_ID", "").strip(), os.getenv("META_APP_SECRET", "").strip()
        if self.host != "graph.facebook.com" or not (app_id and secret):
            return {}
        d = self.client.get(f"{self.base}/debug_token", params={"input_token": self.token,
                                                                "access_token": f"{app_id}|{secret}"}).json().get("data", {})
        return {"valido": d.get("is_valid"), "expira_em": d.get("expires_at") or 0}

    def me(self) -> dict:
        if self.host == "graph.instagram.com":
            return self._req("GET", "me", fields="user_id,username,account_type,media_count,followers_count")
        return self._req("GET", self.user_id, fields="id,username,media_count,followers_count")
