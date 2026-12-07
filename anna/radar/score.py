"""Classificação de pilar e score viral (0–100). Python puro, sem LLM."""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone

from ..textutil import fold

PILLARS = ("ia", "hardware", "games", "cripto", "fronteira")
PILLAR_WEIGHTS = {"ia": 0.45, "hardware": 0.20, "games": 0.15, "cripto": 0.10, "fronteira": 0.10}

# Palavras-chave por pilar (comparadas sem acento, em minúsculas, por fronteira de palavra).
LEXICON: dict[str, dict[str, float]] = {
    "ia": {
        "ai": 2, "a.i.": 2, "ia": 2, "artificial intelligence": 3, "inteligencia artificial": 3, "llm": 3, "llms": 3,
        "language model": 3, "modelo de linguagem": 3, "chatgpt": 3, "gpt": 2, "openai": 3, "anthropic": 3, "claude": 2,
        "gemini": 3, "deepmind": 3, "llama": 2, "mistral": 2, "deepseek": 3, "qwen": 3, "grok": 2, "copilot": 2,
        "agent": 2, "agents": 2, "agente": 2, "agentes": 2, "agentic": 3, "transformer": 2, "diffusion": 2,
        "neural": 2, "machine learning": 3, "fine-tuning": 2, "open-weight": 3, "open source model": 3, "benchmark": 1,
        "inference": 1, "inferencia": 1, "hugging face": 3, "multimodal": 2, "reasoning": 2, "chatbot": 2,
        "generative": 2, "generativa": 2, "token": 1, "tokens": 1, "embedding": 2, "rag": 2, "sora": 2, "midjourney": 2,
    },
    "hardware": {
        "gpu": 3, "gpus": 3, "nvidia": 2, "amd": 2, "intel": 2, "rtx": 3, "radeon": 3, "geforce": 3, "vram": 3,
        "ram": 2, "dram": 3, "ddr5": 3, "ddr6": 3, "gddr7": 3, "hbm": 3, "hbm4": 3, "memory": 1, "memoria": 1,
        "chip": 2, "chips": 2, "semiconductor": 2, "tsmc": 3, "wafer": 2, "nm": 1, "cpu": 2, "processor": 2,
        "processador": 2, "ryzen": 3, "epyc": 3, "xeon": 3, "blackwell": 3, "rubin": 3, "h100": 3, "h200": 3,
        "b200": 3, "mi300": 3, "mi355": 3, "tpu": 3, "npu": 3, "datacenter": 1, "data center": 1, "ssd": 2,
        "motherboard": 2, "placa de video": 3, "placa-mae": 2, "micron": 3, "sk hynix": 3, "samsung": 1, "arm": 1,
        "qualcomm": 2, "snapdragon": 2, "apple silicon": 3, "m5": 1,
    },
    "games": {
        "game": 1, "games": 1, "gaming": 1, "jogo": 1, "jogos": 1, "ai npc": 3, "generative ai": 2, "neural rendering": 3, "dlss": 3, "fsr": 3, "frame generation": 3,
        "ray tracing": 3, "path tracing": 3, "unreal": 3, "unity": 2, "engine": 1, "npc": 3, "npcs": 3, "steam": 1,
        "playstation": 1, "ps5": 1, "xbox": 1, "nintendo": 1, "switch 2": 1, "console": 1, "gpu benchmark": 2,
        "fps": 2, "esports": 2, "procedural": 2, "rtx remix": 3, "xess": 3, "valve": 2, "epic games": 3,
    },
    "cripto": {
        "crypto": 3, "cripto": 3, "bitcoin": 3, "btc": 3, "ethereum": 3, "eth": 2, "blockchain": 3, "stablecoin": 3,
        "defi": 3, "solana": 3, "token": 1, "wallet": 2, "carteira": 1, "exchange": 1, "mining": 2, "mineracao": 2,
        "hack": 1, "exploit": 2, "sec": 1, "etf": 2, "web3": 3, "smart contract": 3, "layer 2": 2, "coinbase": 3,
        "binance": 3, "zero-knowledge": 3, "zk": 2, "post-quantum": 2, "criptografia": 2, "cryptography": 2,
    },
    "fronteira": {
        "robot": 3, "robots": 3, "robotics": 3, "robo": 3, "robotica": 3, "humanoid": 3, "humanoide": 3,
        "quantum": 3, "quantico": 3, "qubit": 3, "qubits": 3, "fusion": 2, "fusao": 2, "space": 1, "spacex": 2,
        "satellite": 2, "brain-computer": 3, "neuralink": 3, "chip implant": 3, "photonic": 3, "fotonico": 3,
        "superconductor": 3, "battery": 2, "bateria": 2, "nuclear": 2, "drone": 2, "drones": 2, "autonomous": 2,
        "self-driving": 3, "waymo": 3, "tesla": 1, "exoskeleton": 3, "lab": 1, "researchers": 1, "pesquisadores": 1,
    },
}

_COMPILED = {
    p: [(re.compile(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])"), w) for k, w in words.items()]
    for p, words in LEXICON.items()
}

# Sinais de impacto: entidades de peso e verbos de evento.
HEAVY_ENTITIES = re.compile(
    r"\b(openai|anthropic|google|deepmind|meta|microsoft|nvidia|amd|intel|apple|tsmc|samsung|deepseek|qwen|alibaba|"
    r"mistral|xai|tesla|spacex|sony|nintendo|valve|epic|coinbase|binance|ethereum|bitcoin|micron|hynix|qualcomm|arm)\b"
)
EVENT_VERBS = re.compile(
    r"\b(launch|launches|launched|release|releases|released|unveil|unveils|announce|announces|announced|open-source|"
    r"open sources|ban|bans|banned|leak|leaks|leaked|acquire|acquires|beats|tops|breaks|record|price|prices|lanca|"
    r"lancou|anuncia|anunciou|revela|vaza|vazou|proibe|compra|supera|recorde|preco)\b"
)
CLICKBAIT = re.compile(r"(you won.t believe|shocking|insane|mind-blowing|this one trick|voce nao vai acreditar|chocante)")
RUMOR = re.compile(r"\b(rumou?r|rumor|leak|leaked|reportedly|could|might|allegedly|vazamento|suposto|supostamente)\b")
DEALS = re.compile(r"\b(deal|deals|discount|% off|sale|coupon|black friday|cyber monday|promo|promocao|cupom|oferta)\b")


def classify(text: str, hint: str | None = None) -> tuple[str, dict[str, float]]:
    t = fold(text)
    scores = {p: 0.0 for p in PILLARS}
    for p, pats in _COMPILED.items():
        for pat, w in pats:
            if pat.search(t):
                scores[p] += w
    if hint in scores:
        scores[hint] += 1.5
    best = max(scores, key=lambda p: scores[p])
    if scores[best] == 0:
        best = hint or "fronteira"
    return best, scores


def relevance(scores: dict[str, float]) -> float:
    """0..1 — quanto o item pertence a algum pilar."""
    top = max(scores.values())
    return min(1.0, top / 6.0)


def has_numbers(text: str) -> bool:
    return bool(re.search(r"\d", text))


def viral_score(*, title: str, summary: str, published_at: datetime, n_domains: int, best_tier: int,
                traction: float, pillar_scores: dict[str, float], pillar_deficit: float = 0.0,
                repeat_similarity: float = 0.0, now: datetime | None = None) -> tuple[float, dict[str, float]]:
    """Score 0–100 conforme docs/02-arquitetura.md §3①."""
    now = now or datetime.now(timezone.utc)
    age_h = max(0.0, (now - published_at).total_seconds() / 3600)
    text = fold(title + " " + summary)

    novelty = math.exp(-age_h / 18)                                  # 1.0 agora → ~0.26 em 24 h
    impact = min(1.0, 0.35 * bool(HEAVY_ENTITIES.search(text)) + 0.35 * bool(EVENT_VERBS.search(text))
                 + 0.30 * has_numbers(title))
    pillar_fit = min(1.0, relevance(pillar_scores) + pillar_deficit)
    coverage = min(1.0, (n_domains - 1) / 3)                         # 1 domínio → 0 · 4+ → 1
    trac = min(1.0, math.log1p(traction) / math.log1p(400))
    traction_c = max(coverage, trac)
    fmt = 0.6 * has_numbers(title + summary) + 0.4 * bool(re.search(r"\bvs\.?\b|versus|compar", text))

    parts = {
        "novidade": 30 * novelty,
        "impacto": 25 * impact,
        "pilar": 20 * pillar_fit,
        "tracao": 15 * traction_c,
        "formato": 10 * min(1.0, fmt),
    }
    penalty = 0.0
    if best_tier >= 3:
        penalty += 8
    if CLICKBAIT.search(text):
        penalty += 10
    if DEALS.search(text):
        penalty += 25                                                # promoção não é pauta
    penalty += 30 * max(0.0, repeat_similarity - 0.4) / 0.6          # repetição recente
    parts["penalidade"] = -penalty
    return max(0.0, sum(parts.values())), parts


def is_rumor(text: str) -> bool:
    return bool(RUMOR.search(fold(text)))
