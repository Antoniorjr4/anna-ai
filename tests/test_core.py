from datetime import datetime, timedelta, timezone

from anna.editorial.formats import GRADE
from anna.editorial.lint import lint_carousel, lint_reel
from anna.editorial.schemas import CarouselScript, ReelScript
from anna.editorial.writer import assemble_caption
from anna.llm.claude_cli import inline_schema
from anna.radar.cluster import Item, cluster
from anna.radar.score import classify, viral_score
from anna.textutil import (canonical_url, entities, extract_numbers, number_supported, quote_in_text,
                           registrable_domain, title_key)

NOW = datetime.now(timezone.utc)


def test_canonical_and_domain():
    assert canonical_url("http://www.Site.com/a/b/?utm_source=x&id=3#frag") == "https://site.com/a/b?id=3"
    assert registrable_domain("https://news.uol.com.br/x") == "uol.com.br"
    assert registrable_domain("https://blogs.nvidia.com/feed") == "nvidia.com"


def test_numbers_normalization():
    assert extract_numbers("RTX com 24GB e 1,5 TB/s por US$ 1.999") == {"24", "1.5", "1999"}
    assert extract_numbers("1,000,000 tokens") == {"1000000"}
    assert number_supported("1.5", {"1500000"})       # 1,5 milhão
    assert number_supported("24", {"23.8"})          # arredondamento
    assert not number_supported("32", {"24"})


def test_quote_verification_is_literal():
    text = "Nvidia said the RTX 5090 ships with 32 GB of GDDR7 memory — a 33% jump."
    assert quote_in_text("ships with 32 GB of GDDR7 memory", text)
    assert quote_in_text("ships  with 32 GB of GDDR7 memory", text)   # espaços normalizados
    assert not quote_in_text("ships with 48 GB of GDDR7 memory", text)  # número trocado reprova
    assert not quote_in_text("32 GB", text)                            # curto demais para valer


def _item(i, title, domain):
    from anna.textutil import tokens
    it = Item(i, domain, 2, None, f"https://{domain}/{i}", title, "", NOW, 0)
    it.toks, it.ents = set(tokens(title)), entities(title)
    return it


def test_cluster_groups_same_event_and_avoids_chaining():
    items = [
        _item(1, "Nvidia launches RTX 5090 with 32GB GDDR7 memory", "a.com"),
        _item(2, "RTX 5090 launched by Nvidia: 32GB of GDDR7", "b.com"),
        _item(3, "Nvidia RTX 5090 review: 32GB GDDR7 tested in games", "c.com"),
        _item(4, "Bitcoin falls below $80,000 as ETF outflows grow", "d.com"),
    ]
    events = cluster(items)
    sizes = sorted(len(e.items) for e in events)
    assert sizes == [1, 3]


def test_classify_and_score():
    pillar, _ = classify("Nvidia RTX 5090 tem 32 GB de VRAM GDDR7")
    assert pillar == "hardware"
    pillar, _ = classify("OpenAI lança novo modelo de linguagem com agentes")
    assert pillar == "ia"
    s_new, _ = viral_score(title="OpenAI launches GPT model with 1M tokens", summary="", published_at=NOW, n_domains=4,
                           best_tier=1, traction=300, pillar_scores={"ia": 8})
    s_old, _ = viral_score(title="OpenAI launches GPT model with 1M tokens", summary="", published_at=NOW - timedelta(hours=40),
                           n_domains=1, best_tier=3, traction=0, pillar_scores={"ia": 8})
    s_deal, _ = viral_score(title="Black Friday deal: RTX 5090 discount", summary="", published_at=NOW, n_domains=4,
                            best_tier=2, traction=0, pillar_scores={"hardware": 8})
    assert s_new > s_old and s_new > s_deal


FC = {
    "title_pt": "Teste", "context_pt": "", "pillar": "hardware", "is_rumor": False, "checked_at": "06/12/2026 22:00 BRT",
    "confirmed_domains": ["a.com", "b.com"], "risk_notes": "",
    "claims": [
        {"id": "C1", "text": "A placa tem 32 GB de memória GDDR7", "kind": "numero", "core": True, "status": "confirmed",
         "domains": ["a.com", "b.com"], "evidence": [{"quote": "ships with 32 GB of GDDR7 memory", "verified": True}]},
        {"id": "C2", "text": "Custa US$ 1.999", "kind": "numero", "core": False, "status": "single_source",
         "domains": ["a.com"], "evidence": [{"quote": "priced at $1,999", "verified": True}]},
    ],
}


def _reel(**over):
    beat = {"narration": "A nova placa chega com 32 GB de memória GDDR7 para IA local e jogos.", "on_screen": "32 GB GDDR7",
            "visual": {"kind": "data_card", "description": "card", "query": "", "data": ["VRAM: 32 GB"]}, "seconds": 7}
    base = {
        "format": "reel", "title_internal": "x",
        "hook": {"spoken": "32 GB de memória numa placa de consumo.", "on_screen": "32 GB numa placa"},
        "beats": [beat] * 6, "closing_line": "Você rodaria modelos locais com essa memória?", "target_seconds": 40,
        "lower_third": "FONTE: a.com · b.com", "claims_used": ["C1"],
        "caption": {"first_line": "Placa com 32 GB de VRAM", "body": "Contexto.", "cta": "Você trocaria de placa, sim ou não?",
                    "hashtags": ["#gpu", "#ialocal", "#hardware"]},
        "cover": {"title": "32 GB de VRAM", "highlight_word": "VRAM"},
    }
    base.update(over)
    return ReelScript.model_validate(base)


def test_lint_reel_pass_and_failures():
    spec = next(s for s in GRADE if s.key == "reel_curiosidade")
    assert lint_reel(_reel(), spec, FC) == []
    bad = _reel(hook={"spoken": "Fala galera, custa US$ 1.999 agora.", "on_screen": "x"}, claims_used=["C2"])
    issues = " ".join(lint_reel(bad, spec, FC))
    assert "fala galera" in issues
    assert "1999" in issues           # número só de fonte única não passa
    assert "C2" in issues


def test_lint_carousel_rules():
    spec = next(s for s in GRADE if s.key == "post_viral")
    data = {"format": "carousel", "title_internal": "x", "claims_used": ["C1"], "source_footer": "FONTE: a.com · b.com",
            "slides": [{"type": "cover", "title": "32 GB de VRAM", "highlight_word": "VRAM", "body": "",
                        "big_number": "32 GB", "quote_author": ""}],
            "caption": {"first_line": "x", "body": "y", "cta": "Sim ou não?", "hashtags": ["#a", "#b", "#c"]},
            "cover": {"title": "32 GB de VRAM", "highlight_word": "VRAM"}}
    assert lint_carousel(CarouselScript.model_validate(data), spec, FC) == []
    data["slides"][0]["big_number"] = "32 GB GDDR7"
    assert any("6 caracteres" in i for i in lint_carousel(CarouselScript.model_validate(data), spec, FC))


def test_caption_assembly_adds_sources_and_crypto_disclaimer():
    cap = {"first_line": "L1", "body": "B", "cta": "C", "hashtags": ["#a", "#b", "#c"]}
    text = assemble_caption(cap, {**FC, "pillar": "cripto"})
    assert "Λ Fontes: a.com · b.com" in text and "Não é recomendação de investimento" in text


def test_inline_schema_has_no_refs():
    import json
    s = json.dumps(inline_schema(ReelScript))
    assert "$ref" not in s and '"additionalProperties": false' in s
    schema = inline_schema(ReelScript)
    cover = schema["properties"]["cover"]
    assert set(cover["required"]) <= set(cover["properties"])  # campo 'title' não pode sumir
    car = inline_schema(CarouselScript)["properties"]["slides"]["items"]
    assert "title" in car["properties"]


def test_title_key_stable():
    assert title_key("Nvidia lança a RTX 5090") == title_key("RTX 5090: Nvidia lança")


def test_reel_card_helpers():
    from anna.media.reel import _bars, _hi, _rows

    assert _rows(["Prazo anterior: vários anos", "sem dois pontos"]) == [("Prazo anterior", "vários anos")]
    bars = _bars(["Antes: 800 MHz", "Core 2000HX: 300 MHz", "Total: 1.200 W", "Boost: 5,8 GHz"])
    assert [b["value"] for b in bars] == [800.0, 300.0, 1200.0, 5.8]
    assert _bars(["Prazo: vários anos"]) == []
    assert _hi(["Modo antes", "Modo novo"]) == 1 and _hi(["P-cores", "E-cores"]) == 0


def test_captions_grouping_and_ass(tmp_path):
    from anna.media.captions import build_ass, group_words
    from anna.media.tts import Word

    words = [Word(f"w{i}", i * 0.3, i * 0.3 + 0.25) for i in range(8)] + [Word("fim.", 3.0, 3.3)]
    groups = group_words(words)
    assert all(len(g) <= 6 for g in groups) and sum(map(len, groups)) == len(words)
    ass = build_ass(words, tmp_path / "c.ass").read_text(encoding="utf-8")
    assert ass.count("Dialogue:") == len(words) and "Sora ExtraBold" in ass


def test_number_chips_follow_narration():
    from anna.media.reel import _chips
    from anna.media.tts import Word

    ws = [Word("Boost", 0.1, 0.4), Word("de", 0.4, 0.5), Word("5,8", 0.5, 0.9), Word("GHz", 0.9, 1.2),
          Word("em", 1.2, 1.3), Word("2027.", 1.3, 1.8)]
    chips = _chips(ws, 4.0, exclude="")
    assert [c["text"] for c in chips] == ["5,8 GHz", "2027"] and chips[0]["t"] == 0.45
    assert [c["text"] for c in _chips(ws, 4.0, exclude="lançamento em 2027")] == ["5,8 GHz"]


def test_tighten_shortens_pauses(tmp_path):
    import shutil
    if not shutil.which("ffmpeg"):
        from anna.config import find_tool
        try:
            find_tool("ffmpeg")
        except Exception:
            import pytest
            pytest.skip("ffmpeg ausente")
    import subprocess
    from anna.config import find_tool
    from anna.media.audio import tighten
    from anna.media.tts import Word

    src = tmp_path / "s.wav"
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "sine=f=300:d=4", "-ar", "48000", str(src)], check=True)
    words = [Word("a", 0.5, 1.0), Word("b", 2.0, 2.5), Word("c", 2.55, 3.0)]
    dur, new = tighten(src, words, tmp_path / "t.wav")
    assert dur < 2.0 and new[0].start < 0.1 and abs((new[2].start - new[1].start) - 0.55) < 1e-6


def test_voice_guide_is_removed_and_caption_keeps_spelling():
    from anna.media import tts

    text = "A ΛNNA testou no Geekbench. É o GPT-6.3 no I/O."
    said = tts.add_guide(tts.spoken_text(text))
    assert said.count(tts.GUIDE) == 2 and "Anna testou no Geek Bench" in said
    toks = said.replace("GPT-6.3", "GPT-6 . 3").replace("I/O", "I O").split()
    words = [tts.Word(t.rstrip(".,:") or t, i, i + 0.5) for i, t in enumerate(toks)]
    out = tts.join_split(tts.restore_written(tts.drop_guide(words), text), text)
    assert [w.text for w in out] == ["A", "ΛNNA", "testou", "no", "Geekbench", "É", "o", "GPT-6.3", "no", "I/O"]


def test_caption_blocks_never_overlap(tmp_path):
    from anna.media.captions import build_ass
    from anna.media.tts import Word

    words = [Word(f"p{i}", i * 0.3, i * 0.3 + 0.28) for i in range(14)]
    ev = [x.split(",")[1:3] for x in build_ass(words, tmp_path / "c.ass").read_text(encoding="utf-8").splitlines() if x.startswith("Dialogue")]
    assert len(ev) == 14 and all(a[1] <= b[0] for a, b in zip(ev, ev[1:]))


def _topic(title, *domains):
    from anna.radar.curiosities import Topic, TopicSource
    return Topic(kind="dica", title_pt=title, why="x", pillar="ia",
                 sources=[TopicSource(url=f"https://{d}/a", title=title) for d in domains])


def test_curiosities_fill_the_night_slot_and_never_mix_with_news(tmp_path, monkeypatch):
    import json

    from anna.db import connect
    from anna.editorial.planner import plan, verified_events
    from anna.radar import curiosities
    from anna.radar.cluster import load_items

    conn = connect(tmp_path / "c.db")
    topics = curiosities.Topics(topics=[_topic("Desenvolvedor criou jogo de corrida completo usando agentes", "blog.com", "site.org"),
                                        _topic("Só rede social conta esse caso aqui", "x.com", "reddit.com", "site.org")])
    monkeypatch.setattr(curiosities, "run_structured", lambda **k: topics)
    ids = curiosities.discover(conn, "2026-12-14")
    assert len(ids) == 1                                    # rede social não conta como fonte
    assert curiosities.discover(conn, "2026-12-15") == []   # tema já sugerido não volta
    assert load_items(conn, 48) == []                       # as páginas não entram no radar de notícias

    fc = json.dumps({"claims": [], "confirmed_domains": ["a.com", "b.com"], "is_rumor": False})
    conn.execute("UPDATE events SET status='verified', factcheck=? WHERE id=?", (fc, ids[0]))
    for i in range(5):
        conn.execute("INSERT INTO events(batch_date,title,pillar,score,item_ids,domains,status,factcheck,created_at,updated_at)"
                     " VALUES ('2026-12-14',?,?,?,'[]','[]','verified',?,'','')", (f"n{i}", ["ia", "games", "hardware"][i % 3], 50 + i, fc))
    by_slot = {a.spec.slot: a for a in plan(conn, "2026-12-14")}
    assert by_slot["21:00"].event_id == ids[0] and not by_slot["21:00"].off_grade and len(by_slot) == 5
    assert ids[0] not in {e["id"] for e in verified_events(conn, "2026-12-14")}

    conn.execute("UPDATE events SET status='quarantined' WHERE id=?", (ids[0],))
    fallback = {a.spec.slot: a for a in plan(conn, "2026-12-14")}
    assert fallback["21:00"].spec.key == "reel_tendencia" and fallback["21:00"].off_grade                      # sem curiosidade aprovada: notícia, sinalizada na revisão


def test_hook_strength_follows_what_worked_on_the_account():
    from anna.editorial.planner import hook_strength

    def fc(title, *claims):
        return {"title_pt": title, "claims": [{"text": t, "status": "confirmed", "kind": "numero"} for t in claims]}

    money = fc("Slotbound, feito por dev solo com código gerado por IA, fatura US$ 1,33 mi", "Receita de US$ 1.332.409")
    feat = fc("Estudantes projetam CPU RISC-V do zero e rodam Doom a 20 FPS")
    flat = fc("Meta fora do ar: Instagram e WhatsApp afetados")
    launch = fc("Google lança Lyria 4 para gerar música")
    assert hook_strength(money) > hook_strength(feat) > 0 > hook_strength(launch) and hook_strength(flat) < 0


def test_three_reels_and_tonight_announces_tomorrows_story(tmp_path):
    import json

    from anna.db import connect
    from anna.editorial.planner import plan

    conn = connect(tmp_path / "t.db")
    fc = json.dumps({"claims": [], "confirmed_domains": ["a.com", "b.com"], "is_rumor": False, "title_pt": "x"})

    def ev(day, title, kind, score, track="curiosidade"):
        conn.execute("INSERT INTO events(batch_date,title,pillar,score,item_ids,domains,status,factcheck,created_at,updated_at,track,kind)"
                     " VALUES (?,?,'games',?,'[]','[]','verified',?,'','',?,?)", (day, title, score, fc, track, kind))
        return conn.execute("SELECT last_insert_rowid()").fetchone()[0]

    dica = ev("2026-12-22", "dica", "dica", 60)
    a, b, c = (ev("2026-12-22", t, "construiu", s) for t, s in (("a", 90), ("b", 80), ("c", 70)))
    for i in range(3):
        ev("2026-12-22", f"n{i}", "", 50, "noticia")
    by = {x.spec.slot: x for x in plan(conn, "2026-12-22")}
    assert by["08:30"].event_id == dica and by["08:30"].spec.key == "reel_dica"
    assert by["21:00"].event_id == a and by["21:00"].next_event == c and by["12:00"].event_id == b
    # o lote grava a reserva; no dia seguinte a história da noite é a anunciada, mesmo com tema novo mais forte
    conn.execute("UPDATE events SET status='reserved' WHERE id=?", (c,))
    conn.execute("INSERT INTO kv(key, value) VALUES ('next_story', ?)", (str(c),))
    ev("2026-12-23", "forte", "construiu", 99)
    assert {x.spec.slot: x for x in plan(conn, "2026-12-23")}["21:00"].event_id == c


def test_caption_puts_follow_request_under_first_line_and_teaser():
    from anna.editorial.writer import assemble_caption

    cap = assemble_caption({"first_line": "Gancho", "body": "b", "cta": "Doom ou GoldenEye?", "hashtags": ["#x"]},
                           {"confirmed_domains": ["a.com"], "checked_at": "hoje"},
                           "Segue a ΛNNA.ai: toda noite um vídeo assim, IA explicada em 1 minuto.", "Amanhã: o PC que roda num relógio")
    assert cap.startswith("👉 Segue a @anna.ai.tech: toda noite") and "minuto.\nGancho" in cap and "Amanhã às 21h: O PC que roda num relógio" in cap
