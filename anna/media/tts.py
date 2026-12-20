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

# Thalita (multilíngue) pronuncia nomes em inglês direito ("OpenAI", "Claude"); a Francisca lia tudo à portuguesa
# ("Cloddy", "OP AI"). O risco da multilíngue, ler em inglês uma frase com nome estrangeiro, é resolvido pelo GUIDE.
VOICE = os.getenv("TTS_VOICE", "pt-BR-ThalitaMultilingualNeural")
# reserva = nova tentativa na mesma voz (trocar de voz no meio do reel soa como outra pessoa)
VOICE_FALLBACK = os.getenv("TTS_VOICE_FALLBACK", VOICE)
RATE = os.getenv("TTS_RATE", "+15%")
ENGINE = os.getenv("TTS_ENGINE", "edge")
# O serviço escolhe o idioma frase a frase, pelo texto. Esta abertura em português, na MESMA frase (por isso termina em
# dois-pontos), garante o português; as palavras dela saem da lista e audio.tighten corta o áudio correspondente.
GUIDE = "Esta é a narração em português do Brasil, com as notícias de hoje, e a próxima informação é a seguinte:"
# Escrita → como mandar para a voz. A legenda continua mostrando a escrita original.
SPOKEN = {"ΛNNA.ai": "Anna ponto ai", "ΛNNA": "Anna", "Geekbench": "Geek Bench", "Ryzen": "Raizen"}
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


def _norm(t: str) -> str:
    return re.sub(r"\W+", "", t).lower()


def spoken_text(text: str) -> str:
    for written, said in SPOKEN.items():
        text = re.sub(rf"(?<!\w){re.escape(written)}(?!\w)", said, text)
    return text


def add_guide(text: str) -> str:
    """Põe a abertura em português antes de cada frase."""
    return " ".join(f"{GUIDE} {x}" for x in re.split(r"(?<=[.!?…])\s+", text.strip()) if x)


def drop_guide(words: list[Word]) -> list[Word]:
    guide = [_norm(w) for w in GUIDE.split()]
    out, i, n = [], 0, len(guide)
    while i < len(words):
        if [_norm(w.text) for w in words[i:i + n]] == guide:
            i += n
        else:
            out.append(words[i])
            i += 1
    return out


def restore_written(words: list[Word], text: str) -> list[Word]:
    """Devolve à legenda a escrita original do que foi trocado em SPOKEN."""
    for written, said in SPOKEN.items():
        if written not in text:
            continue
        parts = [_norm(x) for x in said.split()]
        out, i = [], 0
        while i < len(words):
            group = words[i:i + len(parts)]
            if [_norm(w.text) for w in group] == parts:
                out.append(Word(written, group[0].start, group[-1].end))
                i += len(parts)
            else:
                out.append(words[i])
                i += 1
        words = out
    return words


def join_split(words: list[Word], text: str) -> list[Word]:
    """O serviço às vezes parte uma palavra em várias ("GPT-6 . 3", "I O"); junta de novo conforme o roteiro."""
    toks = [t.strip(".,;:!?…\"'“”()") for t in text.split()]
    out, i, j = [], 0, 0
    while i < len(words):
        for k in range(j, min(j + 5, len(toks))):
            acc, e = _norm(words[i].text), i + 1
            while acc and e < len(words) and len(acc) < len(_norm(toks[k])) and _norm(toks[k]).startswith(acc):
                acc += _norm(words[e].text)
                e += 1
            if acc and acc == _norm(toks[k]):
                out.append(Word(toks[k], words[i].start, words[e - 1].end) if e - i > 1 else words[i])
                i, j = e, k + 1
                break
        else:
            out.append(words[i])
            i += 1
    return out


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
            said = spoken_text(text)
            if engine == "edge" and "Multilingual" in voice:
                sent = add_guide(said)
                raw = asyncio.run(_edge(sent, voice, dest))
                words = drop_guide(raw)
                if len(raw) - len(words) != sent.count(GUIDE) * len(GUIDE.split()) or not words:
                    raise RuntimeError("a abertura em português não foi localizada no áudio")  # nunca deixa vazar no vídeo
            else:
                words = asyncio.run(_edge(said, voice, dest)) if engine == "edge" else _piper(said, dest)
            words = join_split(restore_written(words, text), text)
            return Segment(key, text, dest, probe_duration(dest), words)
        except Exception as exc:  # rede/serviço: tenta a próxima opção
            errors.append(f"{engine}/{voice}: {exc}")
    raise RuntimeError("TTS falhou em todas as opções: " + " | ".join(errors))
