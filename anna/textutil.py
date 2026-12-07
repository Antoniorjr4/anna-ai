"""Utilitários de texto: URL canônica, domínio registrável, tokens, similaridade e números."""
from __future__ import annotations

import html
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Sufixos de dois níveis mais comuns nas nossas fontes.
_TWO_LEVEL_TLDS = {"com.br", "net.br", "org.br", "gov.br", "co.uk", "org.uk", "ac.uk", "com.au", "co.jp", "com.cn"}
_TRACKING_PARAMS = re.compile(r"^(utm_|fbclid|gclid|mc_|ref$|ref_src|cmpid|ncid|taid|smid|guccounter|src$|via$)")

STOPWORDS = set("""
a an and are as at be by for from has have how in into is it its of on or that the their this to was were what when
where which who why will with you your new now just after over more than about can could may might says said use uses
using via vs report reportedly
o a os as um uma uns umas de do da dos das em no na nos nas por para com sem sobre entre e ou que se ao aos à às é são
foi será mais menos novo nova novos novas como já ainda após diz pode podem vai seu sua seus suas este esta isso essa
""".split())


def strip_html(text: str | None) -> str:
    if not text:
        return ""
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def canonical_url(url: str) -> str:
    parts = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=False) if not _TRACKING_PARAMS.match(k.lower())]
    host = parts.netloc.lower().removeprefix("www.").removeprefix("m.")
    path = re.sub(r"/+$", "", parts.path) or "/"
    return urlunsplit(("https", host, path, urlencode(query), ""))


def registrable_domain(url_or_host: str) -> str:
    host = urlsplit(url_or_host).netloc if "://" in url_or_host else url_or_host
    host = host.lower().split(":")[0].removeprefix("www.")
    labels = host.split(".")
    if len(labels) >= 3 and ".".join(labels[-2:]) in _TWO_LEVEL_TLDS:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:]) if len(labels) >= 2 else host


def fold(text: str) -> str:
    """minúsculas sem acento."""
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9\-\.]*[a-z0-9]|[a-z0-9]")


def tokens(text: str) -> list[str]:
    toks = _TOKEN_RE.findall(fold(text))
    out = []
    for t in toks:
        t = t.strip(".-")
        if not t or t in STOPWORDS:
            continue
        if len(t) < 3 and not any(c.isdigit() for c in t):
            continue
        out.append(t)
    return out


def title_key(title: str) -> str:
    return " ".join(sorted(set(tokens(title))))


_ENTITY_RE = re.compile(
    r"\b(?:[A-Z][a-zA-Z0-9]*[A-Z0-9][a-zA-Z0-9\-]*|[A-Z][a-z]+(?:[A-Z][a-z]+)+|[A-Z]{2,}[0-9]*|"
    r"[A-Za-z]+[\- ]?\d+(?:\.\d+)?[A-Za-z]*|[A-Z][a-z]{2,})\b"
)
_ENTITY_STOP = {"the", "a", "an", "how", "why", "what", "new", "this", "with", "for", "and", "you", "your", "its",
                "o", "a", "os", "as", "um", "uma", "como", "por", "que", "nova", "novo", "para", "com", "sem"}


def entities(title: str) -> set[str]:
    """Heurística de entidades: nomes próprios, siglas e nomes de modelo/produto (ex.: RTX 5090, GPT-5)."""
    found = set()
    for m in _ENTITY_RE.findall(title):
        k = fold(m).replace(" ", "-")
        if k in _ENTITY_STOP or len(k) < 2:
            continue
        found.add(k)
    # A primeira palavra do título é capitalizada por regra gramatical, não por ser entidade.
    first = fold(title.split()[0]) if title.split() else ""
    if first and first in found and not re.search(r"[0-9A-Z]", title.split()[0][1:]):
        found.discard(first)
    return found


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def shingles(text: str, k: int = 5) -> set[str]:
    toks = tokens(text)
    return {" ".join(toks[i:i + k]) for i in range(max(0, len(toks) - k + 1))}


# ---------- números ----------

_NUM_RE = re.compile(r"(?<![\w.,])(\d{1,3}(?:[.,  ]\d{3})+|\d+)(?:([.,])(\d+))?")


def extract_numbers(text: str) -> set[str]:
    """Extrai números normalizados como string canônica (ex.: '1,5' → '1.5', '1.000' → '1000', '24GB' → '24')."""
    out: set[str] = set()
    for m in _NUM_RE.finditer(text):
        whole, sep, frac = m.group(1), m.group(2), m.group(3)
        if re.search(r"[.,  ]\d{3}$", whole) and len(re.sub(r"\D", "", whole)) > 3:
            whole = re.sub(r"\D", "", whole)  # separador de milhar
        if frac is not None:
            value = f"{int(whole)}.{frac}".rstrip("0").rstrip(".")
        else:
            value = str(int(whole)) if whole.isdigit() else whole
        out.add(value)
    return out


def number_supported(num: str, allowed: set[str]) -> bool:
    """Um número do roteiro é aceito se aparece nas evidências (com tolerância para arredondamento comum)."""
    if num in allowed:
        return True
    try:
        n = float(num)
    except ValueError:
        return False
    for a in allowed:
        try:
            v = float(a)
        except ValueError:
            continue
        if v == 0:
            continue
        # arredondamento editorial: 1.53 → 1.5, 23.8 → 24, 1000 → 1 (mil), 1500000 → 1.5 (milhão)
        for scale in (1, 1_000, 1_000_000, 1_000_000_000, 1_000_000_000_000):
            vv = v / scale
            if vv and abs(vv - n) / abs(vv) <= 0.051 and (scale == 1 or vv >= 1):
                return True
    return False


def normalize_for_quote(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = text.replace("–", "-").replace("—", "-").replace(" ", " ")
    return re.sub(r"\s+", " ", text).strip().lower()


def quote_in_text(quote: str, text: str) -> bool:
    q = normalize_for_quote(quote).strip(" .\"'…")
    if len(q) < 12:
        return False
    return q in normalize_for_quote(text)


def word_count(text: str) -> int:
    return len(re.findall(r"\b[\wÀ-ÿ'-]+\b", text))
