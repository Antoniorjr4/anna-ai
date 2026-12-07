"""Áudio: trilha instrumental própria (sintetizada no FFmpeg, sem licença de terceiros), ducking e −16 LUFS."""
from __future__ import annotations

import json
import re
import subprocess
import wave
from pathlib import Path

from ..config import find_tool

TARGET_I, TARGET_TP, TARGET_LRA = -16.0, -1.5, 11.0
GAP = 0.06                 # emenda entre trechos de narração (ritmo corrido)
MAX_PAUSE = 0.14           # pausas internas acima disso são encurtadas
KEEP_AFTER, KEEP_BEFORE = 0.07, 0.04   # margens preservadas em volta das palavras (evita cortar fonemas)
SR = 48000

# Trilha própria a 112 BPM: Am – F – C – G (2 compassos por acorde). Camadas: pad, baixo, arpejo, bumbo e chimbal.
BPM = 112
BEAT = 60 / BPM
CHORD = 8 * BEAT
_CHORDS = [(220.00, 261.63, 329.63), (174.61, 220.00, 261.63), (130.81, 164.81, 196.00), (196.00, 246.94, 293.66)]
MUSIC_REL_DB = -7.0        # leito medido 7 dB abaixo da voz (LUFS); o ducking tira mais ~4 dB só durante a fala

def _ff(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([find_tool("ffmpeg"), "-hide_banner", "-y", *args], capture_output=True, text=True,
                          cwd=cwd, check=False, encoding="utf-8", errors="replace")


def _check(proc: subprocess.CompletedProcess, what: str) -> None:
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg ({what}) falhou: {proc.stderr[-1200:]}")


def _freq(voice: int, idx: str = f"floor(mod(t,{4 * CHORD:.4f})/{CHORD:.4f})") -> str:
    a, b, c, d = (ch[voice] for ch in _CHORDS)
    return f"if(eq({idx},0),{a},if(eq({idx},1),{b},if(eq({idx},2),{c},{d})))"


def _arp_freq() -> str:
    step = f"mod(floor(t/{BEAT / 2:.5f}),4)"  # colcheias: 1-2-3-2
    v = [_freq(0), _freq(1), _freq(2), _freq(1)]
    return f"if(eq({step},0),{v[0]},if(eq({step},1),{v[1]},if(eq({step},2),{v[2]},{v[3]})))"


def make_music(duration: float, dest: Path) -> Path:
    d = f"{duration + 0.5:.2f}"
    m8 = f"mod(t,{BEAT / 2:.5f})"
    mb = f"mod(t,{BEAT:.5f})"
    pad = "+".join(f"{amp}*sin(2*PI*{_freq(v)}*t)" for v, amp in ((0, 0.22), (1, 0.18), (2, 0.15)))
    pad_env = f"min(1,mod(t,{CHORD:.4f})*3)*min(1,({CHORD:.4f}-mod(t,{CHORD:.4f}))*3)"
    arp = f"0.30*sin(2*PI*2*({_arp_freq()})*t)*exp(-9*{m8})"
    bass = f"0.45*sin(2*PI*({_freq(0)})/2*t)*(0.35+0.65*exp(-5*{m8}))"
    kick = f"0.9*sin(2*PI*(48+110*exp(-28*{mb}))*{mb})*exp(-7*{mb})"
    hat = f"0.35*(random(0)*2-1)*exp(-55*mod(t+{BEAT / 2:.5f},{BEAT:.5f}))"
    graph = (f"aevalsrc='({pad})*{pad_env}':s=48000:d={d},lowpass=f=1800,aecho=0.8:0.5:180|360:0.25|0.12[pad];"
             f"aevalsrc='{arp}+{bass}':s=48000:d={d},lowpass=f=3200[ton];"
             f"aevalsrc='{kick}':s=48000:d={d},lowpass=f=900[kick];"
             f"aevalsrc='{hat}':s=48000:d={d},highpass=f=7000[hat];"
             f"[pad][ton][kick][hat]amix=inputs=4:weights=0.9 0.7 0.8 0.35:normalize=0,"
             f"afade=t=in:d=0.6,afade=t=out:st={max(0, duration - 1.2):.2f}:d=1.2,aformat=channel_layouts=stereo[out]")
    proc = _ff("-filter_complex", graph, "-map", "[out]", "-ar", "48000", str(dest))
    _check(proc, "trilha")
    return dest


def tighten(src: Path, words: list, dest: Path) -> tuple[float, list]:
    """Remove silêncio do começo/fim e encurta pausas longas entre palavras, usando os tempos do TTS.
    Devolve a nova duração e as palavras com tempos reajustados."""
    if not words:
        _check(_ff("-i", str(src), "-ar", "48000", str(dest)), "tighten")
        return float(json.loads(subprocess.run([find_tool("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of",
                                                "json", str(dest)], capture_output=True, text=True).stdout)["format"]["duration"]), words
    keep = []  # intervalos [a, b) do áudio original
    a = max(0.0, words[0].start - 0.03)
    for w, nxt in zip(words, words[1:]):
        if nxt.start - w.end > MAX_PAUSE:
            keep.append((a, w.end + KEEP_AFTER))
            a = nxt.start - KEEP_BEFORE
    keep.append((a, words[-1].end + 0.12))
    # O corte é feito aqui, por amostra (módulo wave), e não com o filtro aselect do FFmpeg: no FFmpeg 8 (GitHub
    # Actions) o aselect não cortava nada, e as legendas, calculadas sem as pausas, adiantavam a cada frase.
    raw = dest.with_name(dest.stem + "_raw.wav")
    _check(_ff("-i", str(src), "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le", str(raw)), "tighten-decode")
    with wave.open(str(raw), "rb") as r:
        width, pcm = r.getsampwidth(), r.readframes(r.getnframes())
    total = len(pcm) // width
    chunks, bounds, acc_n = [], [], 0
    for ka, kb in keep:
        s0, s1 = max(0, round(ka * SR)), min(total, round(kb * SR))
        if s1 <= s0:
            continue
        bounds.append((ka, (acc_n - s0) / SR))
        chunks.append(pcm[s0 * width:s1 * width])
        acc_n += s1 - s0
    with wave.open(str(dest), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(width)
        w.setframerate(SR)
        w.writeframes(b"".join(chunks))
    raw.unlink(missing_ok=True)
    # novos tempos: desloca cada palavra pelo silêncio removido antes dela
    shifted, k = [], 0
    for wd in words:
        while k + 1 < len(bounds) and wd.start >= bounds[k + 1][0]:
            k += 1
        d = bounds[k][1]
        shifted.append(type(wd)(wd.text, wd.start + d, wd.end + d))
    return acc_n / SR, shifted


def concat_voice(segments: list[Path], durations: list[float], tail: float, dest: Path) -> Path:
    """Junta os trechos com respiro de GAP s e silêncio final (outro)."""
    inputs, filters = [], []
    for i, seg in enumerate(segments):
        inputs += ["-i", str(seg)]
        filters.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo,apad=pad_dur={GAP}[a{i}]")
    filters.append("".join(f"[a{i}]" for i in range(len(segments))) + f"concat=n={len(segments)}:v=0:a=1,apad=pad_dur={tail}[out]")
    proc = _ff(*inputs, "-filter_complex", ";".join(filters), "-map", "[out]", "-ar", "48000", str(dest))
    _check(proc, "concat voz")
    return dest


def mix_and_master(voice: Path, music: Path, dest: Path) -> dict:
    """Ducking por sidechain + loudnorm em duas passadas (−16 LUFS integrado, −1,5 dBTP)."""
    gain_db = (measure_loudness(voice)["integrated_lufs"] or -20) + MUSIC_REL_DB - (measure_loudness(music)["integrated_lufs"] or -20)
    graph = (f"[1:a]volume={gain_db:.2f}dB[m];[0:a]asplit=2[v1][v2];"
             "[m][v1]sidechaincompress=threshold=0.03:ratio=3:attack=60:release=300:makeup=1[duck];"
             "[v2][duck]amix=inputs=2:duration=first:normalize=0[mix]")
    premix = dest.with_name("premix.wav")
    _check(_ff("-i", str(voice), "-i", str(music), "-filter_complex", graph, "-map", "[mix]", "-ar", "48000", str(premix)), "mix")
    p1 = _ff("-i", str(premix), "-af", f"loudnorm=I={TARGET_I}:TP={TARGET_TP}:LRA={TARGET_LRA}:print_format=json", "-f", "null", "-")
    _check(p1, "loudnorm 1")
    m = json.loads(re.findall(r"\{[^{}]+\}", p1.stderr)[-1])
    ln = (f"loudnorm=I={TARGET_I}:TP={TARGET_TP}:LRA={TARGET_LRA}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
          f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
    _check(_ff("-i", str(premix), "-af", ln, "-ar", "48000", str(dest)), "loudnorm 2")
    return m


def measure_loudness(path: Path) -> dict:
    p = _ff("-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-")
    tail = p.stderr[p.stderr.rfind("Summary:"):]
    i = re.search(r"I:\s+(-?[\d.]+) LUFS", tail)
    tp = re.search(r"Peak:\s+(-?[\d.]+) dBFS", tail)
    return {"integrated_lufs": float(i.group(1)) if i else None, "true_peak_dbfs": float(tp.group(1)) if tp else None}
