"""Gemini тасрах, буцаалт, өөр төхөөрөмж дээр шийдсэн мэйл, алгассан хуваарь, загвар, хавсралт."""
import asyncio
import datetime
import json
import types

import pytest

from terre import brain, config, engine, files, journal, learn, store, tasks

OFFICIAL = {"sender": "Боловсролын газар", "subject": "Ирцийн тайлан ирүүлэх тухай", "body": "This is an automatic notification."}


def mail(i, source="gmail", **kw):
    return {"id": f"{source}:{i}", "source": source, "sender": "A", "subject": "S", "body": "b", "snippet": "",
            "received": "2026-12-23T10:00:00+08:00", "meta": {"msg_id": str(i), "thread_id": "t"}, **kw}


class Box:
    """Хуурамч мэйл эх сурвалж: дуудсан үйлдлийг бүртгэнэ."""
    def __init__(self):
        self.calls, self.handled = [], {}

    def apply_action(self, it, a): self.calls.append(a)
    def mark_read(self, it): self.calls.append("mark_read")
    def mark_unread(self, it): self.calls.append("mark_unread")
    def trash(self, it): self.calls.append("trash")
    def untrash(self, it): self.calls.append("untrash"); return {"msg_id": "new", "id_alias": "gmail:new"}
    def check_handled(self, items): return {k: v for k, v in self.handled.items() if k in {i["id"] for i in items}}


@pytest.fixture
def box(monkeypatch):
    b = Box()
    b.inbox = []
    monkeypatch.setattr(engine, "_connector", lambda s: b)

    async def fetch(errors): return list(b.inbox)
    monkeypatch.setattr(engine, "fetch_messages", fetch)
    monkeypatch.setattr(engine.notify, "urgent", lambda u: b.calls.append("toast"))
    return b


def gemini(monkeypatch, reply):
    """reply: dict (хариу) эсвэл Exception."""
    seen = []

    def gen(model, prompt, **kw):
        seen.append(model)
        r = reply(prompt) if callable(reply) else reply
        if isinstance(r, Exception):
            raise r
        return types.SimpleNamespace(text=json.dumps(r) if isinstance(r, dict) else r)
    monkeypatch.setattr(brain, "gemini_key", lambda: "x")
    monkeypatch.setattr(brain, "_gen", gen)
    return seen


def T(cat, **kw):
    return {"category": cat, "summary": "s", "action": "mark_read" if cat == "auto" else "none", "reason": "r", "draft": "", **kw}


def cycle():
    return asyncio.run(engine.run_cycle())


def undo_last(kind=None):
    a = next(r for r in journal.recent(20) if r["can_undo"] and (not kind or r["kind"] == kind))
    return asyncio.run(journal.undo(a["id"]))


# ---------- Gemini тасрах ----------
def test_outage_never_hides_or_reads_mail(box, monkeypatch):
    gemini(monkeypatch, RuntimeError("503 UNAVAILABLE"))
    box.inbox = [mail(1, **OFFICIAL)]
    cycle()
    assert store.get("gmail:1")["status"] == "pending"
    assert box.calls == []


def test_retriage_after_outage(box, monkeypatch):
    gemini(monkeypatch, RuntimeError("503"))
    box.inbox = [mail(1, **OFFICIAL), mail(2, subject="Newsletter")]
    cycle()
    gemini(monkeypatch, lambda p: T("urgent", task="Send report", deadline="2026-12-25") if "automatic notification" in p else T("auto"))
    new = cycle()
    assert [u["id"] for u in new] == ["gmail:1"]
    a, b = store.get("gmail:1"), store.get("gmail:2")
    assert a["status"] == "urgent" and "retriage" not in a["meta"]
    assert b["status"] == "auto_done" and box.calls.count("mark_read") == 1
    assert [t["title"] for t in tasks.open_tasks()] == ["Send report"]
    assert cycle() == []                                  # дахин мэдэгдэхгүй


def test_retriage_leaves_touched_mail(box, monkeypatch):
    gemini(monkeypatch, RuntimeError("503"))
    box.inbox = [mail(1), mail(2)]
    cycle()
    engine.dismiss("gmail:1")
    store.update("gmail:2", draft="миний засвар")
    gemini(monkeypatch, T("auto"))
    cycle()
    assert store.get("gmail:1")["status"] == "dismissed"
    assert store.get("gmail:2")["draft"] == "миний засвар" and store.get("gmail:2")["status"] == "pending"


def test_outage_does_not_wait_for_every_mail(box, monkeypatch):
    seen = gemini(monkeypatch, RuntimeError("timed out"))
    box.inbox = [mail(i) for i in range(10)]
    cycle()
    assert len(seen) == 2 and len(store.by_status(["pending"], 50)) == 10


def test_one_bad_mail_gives_up(box, monkeypatch):
    def reply(p): return ValueError("bad json") if "BAD" in p else T("approve")
    gemini(monkeypatch, reply)
    box.inbox = [mail(1, subject="BAD")]
    cycle()
    for i in range(8):
        store.insert(mail(100 + i, meta={"retriage": 0}), T("approve"), "pending")
        cycle()
    assert "retriage" not in store.get("gmail:1")["meta"]


# ---------- Буцаалт ----------
def test_undo_auto_read_marks_unread(box, monkeypatch):
    gemini(monkeypatch, T("auto"))
    box.inbox = [mail(1)]
    cycle()
    assert store.get("gmail:1")["status"] == "auto_done"
    undo_last("archive")
    assert box.calls == ["mark_read", "mark_unread"] and store.get("gmail:1")["status"] == "auto"


def test_undo_trash_is_not_a_new_mail(box):
    store.insert(mail(1), T("approve"), "pending")
    asyncio.run(engine.trash("gmail:1"))
    undo_last("mail")
    assert store.get("gmail:1")["status"] == "pending" and store.get("gmail:1")["meta"]["msg_id"] == "new"
    assert store.exists("gmail:new")


def test_failed_undo_is_reported(box, monkeypatch):
    store.insert(mail(1), T("approve"), "pending")
    asyncio.run(engine.trash("gmail:1"))

    def boom(it): raise RuntimeError("offline")
    box.untrash = boom
    with pytest.raises(RuntimeError):
        undo_last("mail")
    assert store.get("gmail:1")["status"] == "trashed" and journal.recent(1)[0]["can_undo"]


def test_undo_read_of_local_only_chat(monkeypatch):
    store.insert(mail(1, "gchat"), T("approve"), "pending")
    asyncio.run(engine.mark_read("gchat:1"))
    undo_last("mail")
    assert store.get("gchat:1")["status"] == "pending"


# ---------- Өөр төхөөрөмж ----------
def test_handled_elsewhere(box):
    for i in (1, 2, 3):
        store.insert(mail(i), T("approve"), "pending")
    box.handled = {"gmail:1": "replied", "gmail:2": "moved"}
    cycle()
    assert [store.get(f"gmail:{i}")["status"] for i in (1, 2, 3)] == ["handled", "handled", "pending"]
    undo_last("mail")                                     # буцаасныг дахин хаахгүй
    cycle()
    assert sorted(store.get(f"gmail:{i}")["status"] for i in (1, 2)) == ["handled", "pending"]


def test_sync_error_keeps_open(box):
    store.insert(mail(1), T("approve"), "pending")

    def boom(items): raise OSError("no network")
    box.check_handled = boom
    cycle()
    assert store.get("gmail:1")["status"] == "pending"


def test_gmail_thread_rules():
    pytest.importorskip("googleapiclient")
    from terre.connectors.gmail import _handled_in as h
    m = {"id": "a", "labelIds": ["INBOX", "UNREAD"]}
    assert h([m], "a") is None
    assert h([{"id": "a", "labelIds": ["INBOX"]}], "a") is None                       # зөвхөн уншсан = нээлттэй
    assert h([m, {"id": "b", "labelIds": ["SENT"]}], "a") == "replied"
    assert h([{"id": "b", "labelIds": ["SENT"]}, m], "a") is None                     # өмнөх хариу тооцогдохгүй
    assert h([m, {"id": "b", "labelIds": ["DRAFT"]}], "a") is None
    assert h([{"id": "a", "labelIds": ["TRASH"]}], "a") == "moved"
    assert h([{"id": "a", "labelIds": []}], "a") == "moved"
    assert h([], "a") == "moved"


# ---------- Хуваарь ----------
def at(day, hm):
    h, m = hm.split(":")
    return datetime.datetime(2026, 12, day, int(h), int(m), tzinfo=config.TZ)


def test_schedule_catches_up():
    assert not engine._sched_missed("x", "17:30", at(20, "09:00"))       # анх удаа: гэнэт ажиллахгүй
    assert not engine._sched_missed("x", "17:30", at(20, "17:29"))
    assert engine._sched_missed("x", "17:30", at(20, "17:31"))
    engine._sched_done("x", at(20, "17:31"))
    assert not engine._sched_missed("x", "17:30", at(21, "09:00"))
    assert engine._sched_missed("x", "17:30", at(22, "08:00"))           # 21-нд компьютер унтарсан байв
    engine._sched_done("x", at(22, "08:00"))
    assert not engine._sched_missed("x", "17:30", at(22, "12:00"))
    assert engine._sched_missed("x", "17:30", at(22, "19:00"))


def test_schedule_time_formats():
    assert engine._hm("8:05") == (8, 5) and engine._hm(1050) == (17, 30) and engine._hm("abc") == (8, 30) and engine._hm(None) == (8, 30)


def test_job_retries_then_reports(monkeypatch):
    runs, said = [], []

    async def run(name, params, who): runs.append(name); return {"ok": False, "log": ["School Manager нээгдсэнгүй"]}
    monkeypatch.setattr(engine, "run_command", run)
    monkeypatch.setattr(engine.notify, "info", lambda t, b: said.append((t, b)))
    clock = [1000.0]
    monkeypatch.setattr(engine.time, "time", lambda: clock[0])
    learn.kv_set("sched:sm:Бүрэн нөөцлөл хийх", "2026-01-01T00:00:00+08:00")
    job = {"command": "Бүрэн нөөцлөл хийх", "at": "17:30"}
    for step in (0, 30, 700, 30, 1900, 30):
        clock[0] += step
        asyncio.run(engine._run_job(job))
    assert len(runs) == 3 and len(said) == 1 and "Full backup" in said[0][1]


# ---------- Gemini загвар ----------
def test_retired_model_is_replaced():
    assert brain._model() == "gemini-3.5-flash-lite" and brain._fast() == "gemini-2.5-flash-lite"


def test_model_settings():
    pytest.importorskip("google.genai")
    new, old = brain._cfg("gemini-3.5-flash-lite", temperature=0.3, response_mime_type="application/json"), brain._cfg("gemini-2.5-flash-lite", temperature=0.3)
    assert new.temperature is None and new.thinking_config.thinking_budget is None and new.response_mime_type == "application/json"
    assert new.thinking_config.thinking_level.value.lower() == "minimal"
    assert old.temperature == 0.3 and old.thinking_config.thinking_budget == 0
    assert brain._cfg("gemini-3.8-flash", temperature=0.3).temperature is None


# ---------- Хавсралт ----------
@pytest.mark.parametrize("name", ["a.exe", "a.exe.", "a.exe ", "Тайлан.LNK", "disk.iso", "x\u202exslx.js", "a.jse"])
def test_dangerous_attachment_is_skipped(name):
    assert files.save_attachment(name, b"x") is None


def test_normal_attachment_gets_zone_mark(monkeypatch):
    marked = []
    monkeypatch.setattr(files, "_zone_write", lambda p, *a: marked.append(p))
    p = files.save_attachment("Ирцийн маягт.xlsx", b"data", "Боловсролын газар")
    assert p.endswith("Ирцийн маягт.xlsx") and marked == [p]


def test_zone_mark_survives_move(tmp_path, monkeypatch):
    zones = {str(tmp_path / "a.docx"): files.ZONE_INTERNET}
    (tmp_path / "a.docx").write_bytes(b"x")
    monkeypatch.setattr(files, "_zone_read", zones.get)
    monkeypatch.setattr(files, "_zone_write", lambda p, t: zones.__setitem__(p, t))
    files._shift(str(tmp_path / "a.docx"), str(tmp_path / "b.docx"))
    assert zones[str(tmp_path / "b.docx")] == files.ZONE_INTERNET
