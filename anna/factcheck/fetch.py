"""Busca o texto dos artigos (com cache em disco) para a verificação literal das evidências."""
from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import trafilatura

from ..config import settings


def _cache_path(url: str):
    settings.cache_dir.mkdir(parents=True, exist_ok=True)
    return settings.cache_dir / (hashlib.sha1(url.encode()).hexdigest() + ".json")


def fetch_text(url: str) -> dict:
    """Retorna {url, final_url, ok, text, error}. Texto extraído com trafilatura (sem menus/rodapés)."""
    cp = _cache_path(url)
    if cp.exists():
        return json.loads(cp.read_text(encoding="utf-8"))
    result = {"url": url, "final_url": url, "ok": False, "text": "", "error": None}
    try:
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                                 "Chrome/131.0 Safari/537.36", "Accept-Language": "en-US,en;q=0.8,pt-BR;q=0.7"}
        r = httpx.get(url, headers=headers, timeout=settings.http_timeout_s, follow_redirects=True)
        r.raise_for_status()
        result["final_url"] = str(r.url)
        text = trafilatura.extract(r.text, include_comments=False, include_tables=True, favor_recall=True) or ""
        result["text"] = text.strip()
        result["ok"] = len(result["text"]) >= 200
        if not result["ok"]:
            result["error"] = "texto extraído muito curto (paywall/JS?)"
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
    if result["ok"] or (result["error"] and "40" in result["error"]):
        cp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return result


def fetch_many(urls: list[str], workers: int = 6) -> dict[str, dict]:
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return dict(zip(urls, pool.map(fetch_text, urls)))
