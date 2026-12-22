"""Warm-up da conta (aprovado na Fase 1): 2 → 2 → 3 → 4 → 5 peças/dia ao longo de 5 semanas (o
começo em 2, com notícia + curiosidade, foi pedido do dono em 13/12/2026).
A primeira peça é publicada manualmente pelo app; nada de curtir/seguir/DM automáticos."""
from __future__ import annotations

import os
from datetime import date

from ..db import kv_get, kv_set

# Ordem de prioridade dos slots quando o teto do dia é menor que 5:
# História da noite → curiosidade com número → utilidade da manhã → carrossel deep dive → post viral.
SLOT_PRIORITY = ("21:00", "12:00", "08:30", "15:30", "18:30")


def start_date(conn) -> date:
    raw = kv_get(conn, "warmup_start")
    if not raw:
        raw = os.getenv("WARMUP_START", "").strip() or date.today().isoformat()
        kv_set(conn, "warmup_start", raw)
    return date.fromisoformat(raw)


def daily_cap(conn, day: date) -> int:
    if os.getenv("WARMUP", "on").strip().lower() == "off":
        return 5
    weeks = max(0, (day - start_date(conn)).days // 7)
    return min(5, max(3, 1 + weeks))  # 3 reels/dia desde 22/12/2026, a pedido do dono


def selected_slots(conn, day: date, available: list[str]) -> list[str]:
    cap = daily_cap(conn, day)
    ordered = [s for s in SLOT_PRIORITY if s in available]
    return sorted(ordered[:cap])


def manual_first_pending(conn) -> bool:
    return kv_get(conn, "first_manual_done", "0") != "1"
