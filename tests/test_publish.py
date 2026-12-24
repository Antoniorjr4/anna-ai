"""Fase 4 sem rede: Telegram, Graph API e R2 simulados."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from anna.config import settings
from anna.db import connect, kv_get, kv_set
from anna.publish import flow
from anna.publish.instagram import Instagram
from anna.publish.r2 import R2
from anna.publish.telegram import Telegram
from anna.publish.warmup import daily_cap, selected_slots


# ------------------------------------------------------------------ dublês
class FakeTG(Telegram):
    def __init__(self, updates=None):
        super().__init__(token="T", chat_id="42")
        self.sent: list[tuple] = []
        self._updates = updates or []

    def call(self, method, data=None, files=None, timeout=None):
        self.sent.append((method, data or {}))
        if method == "getUpdates":
            ups, self._updates = self._updates, []
            return ups
        if method == "sendMediaGroup":
            return [{"message_id": 10 + i} for i in range(len(json.loads(data["media"])) if isinstance(data["media"], str) else len(data["media"]))]
        return {"message_id": len(self.sent)}

    def texts(self) -> list[str]:
        return [d.get("text", "") for m, d in self.sent if m == "sendMessage"]


class FakeS3:
    def __init__(self):
        self.objects: dict[str, int] = {}
        self.deleted: list[str] = []

    def list_objects_v2(self, **kw):
        return {"Contents": [{"Key": k, "Size": v, "LastModified": datetime.now(timezone.utc)} for k, v in self.objects.items()],
                "IsTruncated": False}

    def upload_file(self, path, bucket, key, ExtraArgs=None):
        self.objects[key] = 100

    def delete_objects(self, Bucket, Delete):
        for o in Delete["Objects"]:
            self.objects.pop(o["Key"], None)
            self.deleted.append(o["Key"])


def _graph_transport(log: list):
    counter = iter(range(100, 999))

    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        body = dict(httpx.QueryParams(req.content.decode())) if req.method == "POST" else dict(req.url.params)
        log.append((req.method, path, body))
        if path.endswith("content_publishing_limit"):
            return httpx.Response(200, json={"data": [{"quota_usage": 2, "config": {"quota_total": 50}}]})
        if path.endswith("/media_publish"):
            return httpx.Response(200, json={"id": "MEDIA1"})
        if path.endswith("/media"):
            return httpx.Response(200, json={"id": f"C{next(counter)}"})
        if req.method == "GET" and body.get("fields") == "status_code,status":
            return httpx.Response(200, json={"status_code": "FINISHED"})
        if req.method == "GET" and body.get("fields") == "permalink":
            return httpx.Response(200, json={"permalink": "https://instagram.com/p/X"})
        return httpx.Response(400, json={"error": {"message": "inesperado", "code": 100}})

    return httpx.MockTransport(handler)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("ANNA_DRY_RUN", raising=False)
    monkeypatch.setenv("R2_PUBLIC_BASE_URL", "https://pub.example.r2.dev")
    conn = connect(tmp_path / "t.db")
    media = tmp_path / "midia" / "12h00_carousel_deepdive"
    media.mkdir(parents=True)
    for i in (1, 2, 3):
        (media / f"slide_{i:02d}.jpg").write_bytes(b"\xff\xd8jpeg")
    piece = {"slot": "12:00", "format": "carousel_deepdive", "label": "Carrossel", "pillar": "hardware", "off_grade": False,
             "script": {"format": "carousel", "caption": {"final_text": "Legenda #a #b #c"}},
             "factcheck": {"title_pt": "Pauta de teste", "confirmed_domains": ["a.com", "b.com"], "checked_at": "07/12/2026 05:40 BRT",
                           "is_rumor": False},
             "lint": {"passed": True, "issues": []}}
    pf = tmp_path / "12h00_carousel_deepdive.json"
    pf.write_text(json.dumps(piece), encoding="utf-8")
    day = (datetime.now(settings.tz) + timedelta(days=1)).date().isoformat()
    pid = flow.register(conn, day, piece, pf, media, "review")
    return conn, pid, day


def _click(data: str, uid: int = 1) -> dict:
    return {"update_id": uid, "callback_query": {"id": "cb", "data": data, "message": {"message_id": 5, "chat": {"id": 42}}}}


def _cb(conn, action: str, pid: int) -> str:
    return flow.cb_data(action, conn.execute("SELECT * FROM publications WHERE id=?", (pid,)).fetchone())


# ------------------------------------------------------------------ testes
def test_first_approval_goes_manual_then_auto(env):
    conn, pid, _ = env
    tg = FakeTG([_click(_cb(conn, "a", pid))])
    flow.handle_updates(tg, conn)
    assert conn.execute("SELECT status FROM publications WHERE id=?", (pid,)).fetchone()["status"] == "manual_pending"
    assert any(m == "sendDocument" for m, _ in tg.sent)          # arquivos originais para postar à mão
    tg2 = FakeTG([_click(_cb(conn, "m", pid), 2)])
    flow.handle_updates(tg2, conn)
    assert kv_get(conn, "first_manual_done") == "1"
    assert conn.execute("SELECT status FROM publications WHERE id=?", (pid,)).fetchone()["status"] == "manual_done"


def test_stranger_is_ignored(env):
    conn, pid, _ = env
    up = _click(_cb(conn, "a", pid))
    up["callback_query"]["message"]["chat"]["id"] = 999
    flow.handle_updates(FakeTG([up]), conn)
    assert conn.execute("SELECT status FROM publications WHERE id=?", (pid,)).fetchone()["status"] == "review"


def test_adjust_collects_feedback_and_queues_job(env, monkeypatch):
    conn, pid, _ = env
    spawned = []
    monkeypatch.setattr(flow, "spawn_worker", lambda: spawned.append(1))
    tg = FakeTG([_click(_cb(conn, "j", pid)), {"update_id": 2, "message": {"text": "gancho mais forte", "chat": {"id": 42}}}])
    flow.handle_updates(tg, conn)
    row = conn.execute("SELECT status, feedback FROM publications WHERE id=?", (pid,)).fetchone()
    assert row["status"] == "regenerating" and row["feedback"] == "gancho mais forte"
    assert json.loads(kv_get(conn, "jobs"))[0] == {"pid": pid, "op": "adjust", "feedback": "gancho mais forte"}
    assert spawned


def test_publish_carousel_via_graph_and_r2_cleanup(env):
    conn, pid, _ = env
    kv_set(conn, "first_manual_done", "1")
    flow.set_status(conn, pid, "approved")
    calls: list = []
    ig = Instagram(token="TOK", user_id="IGU", transport=_graph_transport(calls), sleep=lambda s: None)
    s3 = FakeS3()
    pub = conn.execute("SELECT * FROM publications WHERE id=?", (pid,)).fetchone()
    flow.publish_one(conn, pub, ig, R2(client=s3))
    row = conn.execute("SELECT * FROM publications WHERE id=?", (pid,)).fetchone()
    assert row["status"] == "published" and row["media_id"] == "MEDIA1" and row["permalink"].endswith("/X")
    posts = [(p, b) for m, p, b in calls if m == "POST"]
    assert sum(1 for p, b in posts if b.get("is_carousel_item") == "true") == 3
    parent = next(b for p, b in posts if b.get("media_type") == "CAROUSEL")
    assert len(parent["children"].split(",")) == 3 and parent["caption"].startswith("Legenda")
    assert s3.objects == {} and len(s3.deleted) == 3                  # nada fica no R2


def test_review_expires_after_late_limit(env, monkeypatch):
    conn, pid, _ = env
    past = (datetime.now(settings.tz) - timedelta(hours=4)).isoformat()
    conn.execute("UPDATE publications SET scheduled_at=? WHERE id=?", (past, pid))
    conn.commit()
    tg = FakeTG()
    flow.publish_due(tg, conn, ig=Instagram(token="", user_id=""), r2=R2(client=FakeS3()), sleep=lambda s: None)
    assert conn.execute("SELECT status FROM publications WHERE id=?", (pid,)).fetchone()["status"] == "expired"
    assert any("expirou" in t for t in tg.texts())


def test_dry_run_publishes_without_network(env, monkeypatch):
    conn, pid, _ = env
    monkeypatch.setenv("ANNA_DRY_RUN", "1")
    soon = (datetime.now(settings.tz) - timedelta(minutes=1)).isoformat()
    conn.execute("UPDATE publications SET scheduled_at=?, status='approved' WHERE id=?", (soon, pid))
    conn.commit()
    tg = FakeTG()
    out = flow.publish_due(tg, conn, ig=Instagram(token="", user_id=""), r2=R2(client=FakeS3()), sleep=lambda s: None)
    assert out == ["12:00"]
    assert conn.execute("SELECT status FROM publications WHERE id=?", (pid,)).fetchone()["status"] == "published"


def test_paused_blocks_publishing(env, monkeypatch):
    conn, pid, _ = env
    monkeypatch.setenv("ANNA_DRY_RUN", "1")
    kv_set(conn, "paused", "1")
    conn.execute("UPDATE publications SET scheduled_at=?, status='approved' WHERE id=?",
                 ((datetime.now(settings.tz) - timedelta(minutes=1)).isoformat(), pid))
    conn.commit()
    assert flow.publish_due(FakeTG(), conn, sleep=lambda s: None) == []


def test_warmup_cap_grows_weekly(tmp_path, monkeypatch):
    monkeypatch.delenv("WARMUP", raising=False)
    conn = connect(tmp_path / "w.db")
    kv_set(conn, "warmup_start", "2026-12-07")
    assert daily_cap(conn, date(2026, 12, 7)) == 3 and daily_cap(conn, date(2026, 12, 14)) == 3
    assert daily_cap(conn, date(2027, 2, 1)) == 5
    assert selected_slots(conn, date(2026, 12, 15), ["08:30", "12:00", "15:30", "18:30", "21:00"]) == ["08:30", "12:00", "21:00"]


def test_pillar_bonus_needs_three_posts(tmp_path):
    conn = connect(tmp_path / "m.db")
    now = datetime.now(timezone.utc).isoformat()
    for i, (pillar, saved) in enumerate([("ia", 30)] * 3 + [("games", 5)] * 3 + [("cripto", 50)]):
        conn.execute("""INSERT INTO publications(batch_date, slot, format, kind, pillar, title, status, scheduled_at, media_dir,
                        piece_file, caption, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (f"2026-12-{i + 1:02d}", "12:00", "f", "carousel", pillar, "t", "published", now, "", "", "", now))
        pid = conn.execute("SELECT last_insert_rowid() id").fetchone()["id"]
        conn.execute("INSERT INTO metrics(publication_id, media_id, label, data, taken_at) VALUES (?,?,?,?,?)",
                     (pid, "M", "72h", json.dumps({"reach": 1000, "saved": saved}), now))
    conn.commit()
    bonus = flow.pillar_bonus(conn)
    assert set(bonus) == {"ia", "games"} and bonus["ia"] > 0 > bonus["games"] and -6 <= bonus["games"]


def test_caption_limits():
    assert flow.caption_problems("ok #a") == []
    assert flow.caption_problems("x" * 2300) and flow.caption_problems(" ".join(f"#t{i}" for i in range(31)))


def test_worker_regenerates_and_resends(env, monkeypatch):
    conn, pid, day = env
    import anna.pipeline as pipeline

    flow.set_status(conn, pid, "regenerating", feedback="mais curto")
    kv_set(conn, "jobs", json.dumps([{"pid": pid, "op": "adjust", "feedback": "mais curto"}]))
    pub = conn.execute("SELECT * FROM publications WHERE id=?", (pid,)).fetchone()
    new_piece = json.loads(open(pub["piece_file"], encoding="utf-8").read())
    new_piece["script"]["caption"]["final_text"] = "Legenda nova #a #b #c"
    seen = {}
    monkeypatch.setattr(pipeline, "regenerate_slot", lambda d, s, feedback=None, replace=False: seen.update(f=feedback) or new_piece)
    monkeypatch.setattr(flow, "render_piece", lambda piece, media_dir: None)
    db_file = conn.execute("PRAGMA database_list").fetchone()[2]
    monkeypatch.setattr(flow, "connect", lambda: connect(__import__("pathlib").Path(db_file)))
    tg = FakeTG()
    monkeypatch.setattr(flow, "Telegram", lambda: tg)
    assert flow.run_worker() == 1
    conn = connect(__import__("pathlib").Path(db_file))
    row = conn.execute("SELECT status, caption, feedback FROM publications WHERE id=?", (pid,)).fetchone()
    assert seen["f"] == "mais curto" and row["status"] == "review" and row["caption"].startswith("Legenda nova")
    assert any("Ajuste aplicado" in t for t in tg.texts())


def test_media_staged_at_review_and_released_on_discard(env, monkeypatch):
    conn, pid, _ = env
    s3 = FakeS3()
    monkeypatch.setattr(flow, "R2", lambda *a, **k: R2(client=s3))
    assert flow.stage_media(conn, pid)
    row = conn.execute("SELECT media_urls, r2_keys FROM publications WHERE id=?", (pid,)).fetchone()
    urls = json.loads(row["media_urls"])["files"]
    assert len(urls) == 3 and all(u.startswith("https://pub.example.r2.dev/") for u in urls) and len(s3.objects) == 3
    flow.handle_updates(FakeTG([_click(_cb(conn, "d", pid))]), conn)
    assert s3.objects == {} and conn.execute("SELECT r2_keys FROM publications WHERE id=?", (pid,)).fetchone()["r2_keys"] == "[]"


def test_publish_uses_staged_urls_without_local_files(env, monkeypatch):
    conn, pid, _ = env
    s3 = FakeS3()
    assert flow.stage_media(conn, pid, R2(client=s3))
    conn.execute("UPDATE publications SET media_dir='/nao/existe' WHERE id=?", (pid,))  # outra máquina (nuvem)
    conn.commit()
    calls: list = []
    ig = Instagram(token="TOK", user_id="IGU", transport=_graph_transport(calls), sleep=lambda s: None)
    flow.publish_one(conn, conn.execute("SELECT * FROM publications WHERE id=?", (pid,)).fetchone(), ig, R2(client=s3))
    assert conn.execute("SELECT status FROM publications WHERE id=?", (pid,)).fetchone()["status"] == "published"
    assert s3.objects == {}


def test_host_follows_token_format(monkeypatch):
    from anna.publish.instagram import Instagram, host_for
    monkeypatch.delenv("IG_API_HOST", raising=False)
    assert host_for("EAAgxyz") == "graph.facebook.com"
    assert host_for("IGAAxyz") == "graph.instagram.com"
    assert host_for("") == "graph.instagram.com"
    assert Instagram(token="EAAg1", user_id="1").host == "graph.facebook.com"


def test_manual_kit_rerenders_when_media_is_gone(env, monkeypatch):
    conn, pid, _ = env
    import shutil
    from pathlib import Path
    pub = conn.execute("SELECT * FROM publications WHERE id=?", (pid,)).fetchone()
    shutil.rmtree(pub["media_dir"])  # máquina nova da nuvem: nada no disco e nada no R2
    rendered = []

    def fake_render(piece, d):
        rendered.append(d)
        d.mkdir(parents=True, exist_ok=True)
        names = ["reel.mp4", "cover.jpg"] if pub["kind"] == "reel" else ["slide_01.jpg", "slide_02.jpg"]
        for n in names:
            (d / n).write_bytes(b"x")

    monkeypatch.setattr(flow, "render_piece", fake_render)
    files, _ = flow.local_media(pub)
    assert rendered and all(f.exists() for f in files)


def test_old_button_from_other_notebook_is_ignored(env):
    conn, pid, _ = env
    tg = FakeTG([_click(f"a:{pid}"), _click(f"a:{pid}:deadbeef", 2)])
    flow.handle_updates(tg, conn)
    assert conn.execute("SELECT status FROM publications WHERE id=?", (pid,)).fetchone()["status"] == "review"


def test_extra_piece_is_rendered_and_sent_for_review(env, monkeypatch):
    from pathlib import Path

    conn, pid, _ = env
    noon = datetime.now(settings.tz).replace(hour=12, minute=3, second=0, microsecond=0)
    monkeypatch.setattr(flow, "now_local", lambda: noon)
    conn.execute("UPDATE publications SET status='skipped_warmup', batch_date=? WHERE id=?", (noon.date().isoformat(), pid))
    conn.commit()
    assert "já passou" in flow.request_extra(conn, at="09:00")
    monkeypatch.setattr(flow, "spawn_worker", lambda: None)
    tg = FakeTG([{"update_id": 1, "message": {"text": "/extra", "chat": {"id": 42}}}])
    flow.handle_updates(tg, conn)
    assert any("às 12:50" in t for t in tg.texts())               # 12:03 + 40 min, arredondado para cima
    assert "Não há mais peças" in flow.request_extra(conn)

    db_file = Path(conn.execute("PRAGMA database_list").fetchone()[2])
    monkeypatch.setattr(flow, "connect", lambda: connect(db_file))
    monkeypatch.setattr(flow, "Telegram", lambda: tg)
    monkeypatch.setattr(flow, "stage_media", lambda *a: True)
    monkeypatch.setattr(flow, "render_piece", lambda piece, media_dir: None)
    assert flow.run_worker() == 1
    row = connect(db_file).execute("SELECT status, scheduled_at FROM publications WHERE id=?", (pid,)).fetchone()
    assert row["status"] == "review" and "T12:50" in row["scheduled_at"]


def test_failed_extra_goes_back_to_the_shelf(env, monkeypatch):
    from pathlib import Path

    conn, pid, _ = env
    flow.set_status(conn, pid, "regenerating")
    kv_set(conn, "jobs", json.dumps([{"pid": pid, "op": "extra"}]))
    db_file = Path(conn.execute("PRAGMA database_list").fetchone()[2])
    tg = FakeTG()
    monkeypatch.setattr(flow, "connect", lambda: connect(db_file))
    monkeypatch.setattr(flow, "Telegram", lambda: tg)

    def boom(*_):
        raise RuntimeError("render quebrou")
    monkeypatch.setattr(flow, "render_piece", boom)
    assert flow.run_worker() == 0
    assert connect(db_file).execute("SELECT status FROM publications WHERE id=?", (pid,)).fetchone()["status"] == "skipped_warmup"
    assert any("render quebrou" in t for t in tg.texts())


def test_cta_test_tracks_four_videos_and_reports_once(env):
    conn, pid, day = env

    class IG:
        def __init__(self, n):
            self.n = n

        def me(self):
            return {"followers_count": self.n}

    st = flow.cta_test_start(conn, IG(11))
    assert st["followers0"] == 11 and flow.cta_test_start(conn, IG(99))["followers0"] == 11
    ids = []
    for i in range(5):
        conn.execute("""INSERT INTO publications(batch_date, slot, format, kind, pillar, title, status, scheduled_at, media_dir,
                        piece_file, caption, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (day, f"2{i}:00", "reel_curiosidade", "reel", "ia", "t", "published", "2026-12-20T21:00:00-03:00", "", "",
                      "texto\n\nSegue a @anna.ai.tech: toda noite um vídeo assim", "x"))
        ids.append(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        flow._cta_track(conn, conn.execute("SELECT * FROM publications WHERE id=?", (ids[-1],)).fetchone())
    assert flow._cta_state(conn)["ids"] == ids[:4]
    tg = FakeTG()
    assert flow.cta_test_report(tg, conn, IG(20)) is None            # sem métricas de 24 h ainda
    for k, pid_ in enumerate(ids[:4]):
        conn.execute("INSERT INTO metrics(publication_id, media_id, label, data, taken_at) VALUES (?,?,?,?,?)",
                     (pid_, "m", "24h", json.dumps({"views": 250}), "x"))
    text = flow.cta_test_report(tg, conn, IG(20))
    assert "11 → 20 (+9" in text and "9.0 seguidor" in text
    assert flow.cta_test_report(tg, conn, IG(30)) is None            # só uma vez


def test_promise_goes_to_caption_with_handle():
    from anna.editorial.writer import assemble_caption

    cap = assemble_caption({"first_line": "a", "body": "b", "cta": "c", "hashtags": ["#x"]},
                           {"confirmed_domains": ["a.com"], "checked_at": "hoje"},
                           "Segue a ΛNNA.ai: toda noite um vídeo assim, IA explicada em 1 minuto.")
    assert "Segue a @anna.ai.tech: toda noite" in cap and flow.CTA_MARK in cap


def test_facebook_reel_upload_flow_and_caption():
    import httpx

    from anna.publish.instagram import Instagram

    calls = []

    def handler(req: httpx.Request):
        body = req.content.decode()
        calls.append((req.method, req.url.host, req.url.path, body, req.headers.get("file_url")))
        if req.url.path.endswith("/me/accounts"):
            return httpx.Response(200, json={"data": [{"id": "P1", "access_token": "PT",
                                                       "instagram_business_account": {"id": "IG1"}}]})
        if "upload_phase=start" in body:
            return httpx.Response(200, json={"video_id": "V1"})
        if req.url.host == "rupload.facebook.com":
            return httpx.Response(200, json={"success": True})
        if req.url.path.endswith("/V1"):
            return httpx.Response(200, json={"status": {"uploading_phase": {"status": "complete"}}})
        return httpx.Response(200, json={"success": True})

    ig = Instagram(token="EAAx", user_id="IG1", transport=httpx.MockTransport(handler), sleep=lambda s: None)
    assert ig.facebook_reel("https://m/v.mp4", "legenda") == "V1"
    assert calls[2][1] == "rupload.facebook.com" and calls[2][4] == "https://m/v.mp4"
    assert "upload_phase=finish" in calls[-1][3] and "video_state=PUBLISHED" in calls[-1][3] and "access_token=PT" in calls[-1][3]
    assert flow.facebook_caption("👉 Segue a @anna.ai.tech: todo dia") == "👉 Segue a ΛNNA.ai: todo dia"

    none = Instagram(token="EAAx", user_id="IG1", sleep=lambda s: None,
                     transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"data": []})))
    assert none.facebook_page() is None
