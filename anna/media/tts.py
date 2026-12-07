"""Narração gratuita: edge-tts (vozes neurais PT-BR) com fallback offline Piper. Retorna tempos por palavra."""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import edge_tts

from ..config import find_tool

# Francisca: só português. A Thalita (multilíngue) lia em inglês frases que começam com nome estrangeiro.
VOICE = os.getenv("TTS_VOICE", "pt-BR-FranciscaNeural")
# reserva = nova tentativa na mesma voz (trocar de voz no meio do reel soa como outra pessoa)
VOICE_FALLBACK = os.getenv("TTS_VOICE_FALLBACK", VOICE)
RATE = os.getenv("TTS_RATE", "+15%")
ENGINE = os.getenv("TTS_ENGINE", "edge")
PIPER_MODEL = os.getenv("PIPER_MODEL", "")  # caminho do .onnx pt_BR (ex.: pt_BR-faber-medium.onnx)


@dataclass
class Word:
    text: str
    start: float
    end: float


@dataclass
class Segment:
    key: str
    text: str
    audio: Path
    duration: float
    words: list[Word] = field(default_factory=list)


def probe_duration(path: Path) -> float:
    out = subprocess.run([find_tool("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return float(json.loads(out)["format"]["duration"])


async def _edge(text: str, voice: str, dest: Path) -> list[Word]:
    comm = edge_tts.Communicate(text, voice, rate=RATE, boundary="WordBoundary")
    words: list[Word] = []
    with dest.open("wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start = chunk["offset"] / 1e7
                words.append(Word(chunk["text"], start, start + chunk["duration"] / 1e7))
    if dest.stat().st_size < 1000:
        raise RuntimeError("edge-tts devolveu áudio vazio")
    return words


def _piper(text: str, dest: Path) -> list[Word]:
    """Fallback offline. O Piper não devolve tempos: distribuímos pela duração proporcional ao tamanho das palavras."""
    exe = shutil.which("piper")
    if not exe or not PIPER_MODEL:
        raise RuntimeError("Piper indisponível: instale `pip install piper-tts` e defina PIPER_MODEL no .env")
    wav = dest.with_suffix(".wav")
    subprocess.run([exe, "--model", PIPER_MODEL, "--output_file", str(wav)], input=text, text=True, check=True,
                   capture_output=True)
    subprocess.run([find_tool("ffmpeg"), "-y", "-v", "error", "-i", str(wav), str(dest)], check=True)
    dur = probe_duration(dest)
    toks = re.findall(r"\S+", text)
    weights = [len(t) + 2 for t in toks]
    total, t, words = sum(weights), 0.0, []
    for tok, w in zip(toks, weights):
        span = dur * w / total
        words.append(Word(tok.strip(".,;:!?…\"'"), t, t + span * 0.9))
        t += span
    return words


def synthesize(key: str, text: str, out_dir: Path) -> Segment:
    out_dir.mkdir(parents=True, exist_ok=True)
    dest = out_dir / f"{key}.mp3"
    errors = []
    attempts = [("edge", VOICE), ("edge", VOICE_FALLBACK), ("piper", "")] if ENGINE == "edge" else [("piper", "")]
    for engine, voice in attempts:
        try:
            words = asyncio.run(_edge(text, voice, dest)) if engine == "edge" else _piper(text, dest)
            return Segment(key, text, dest, probe_duration(dest), words)
        except Exception as exc:  # rede/serviço: tenta a próxima opção
            errors.append(f"{engine}/{voice}: {exc}")
    raise RuntimeError("TTS falhou em todas as opções: " + " | ".join(errors))
