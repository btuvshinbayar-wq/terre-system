"""“Өнөөдөр ямар ажил байна”, аюулгүй байдлын мэйл, config.yaml-ийг самбараас засах."""
import asyncio
import datetime

import pytest
import yaml

from terre import agenda, brain, config, engine, learn, store, tasks
from terre.config import now


def day(k):
    return (now().date() + datetime.timedelta(days=k)).isoformat()


def item(i, status, **kw):
    it = {"id": f"gmail:{i}", "source": "gmail", "sender": "A", "subject": "S", "snippet": "", "body": "", "received": now().isoformat(),
          "meta": {"from_addr": "a@b.mn"}, **kw}
    store.insert(it, {"category": "x", "summary": f"sum {i}", "action": "mark_read"}, status)
    return it


@pytest.fixture(autouse=True)
def state():
    engine.STATE.update(calendar=[], sm_state=None, last_run="x")
    yield
    engine.STATE.update(calendar=[], sm_state=None, last_run=None)


def plan(name, a, b):
    return {"id": name, "activity": name, "startDate": a, "endDate": b, "status": ""}


def test_overdue_and_waiting_are_never_forgotten():
    for i in range(3):
        item(i, "pending")
        tasks.add(f"t{i}", day(-2))
    engine.STATE["sm_state"] = {"agenda": {"today": [], "upcoming": [plan("u", day(3), day(3))], "overdue": [plan("o", day(-4), day(-3))]}}
    r = agenda.answer()
    assert r["say"] == ("Today you have 3 messages waiting for your reply. You also have 3 overdue tasks and 1 overdue School Manager plan. "
                        "Your calendar is clear today.")
    assert [s["key"] for s in r["sections"]] == ["waiting", "tasks_late", "sm_late"]
    assert "seven days: 1 School Manager plan" in agenda.answer(week=True)["say"]


def test_everything_together(monkeypatch):
    item(1, "urgent")
    tasks.add("now", day(0))
    engine.STATE["calendar"] = [{"time": "10:00", "title": "Хурал"}, {"time": "14:00", "title": "Уулзалт"}]
    engine.STATE["sm_state"] = {"agenda": {"today": [plan("p", day(0), day(0))], "upcoming": [], "overdue": []}}
    assert agenda.answer()["say"] == ("Today you have 1 urgent message, 1 School Manager plan and 1 task due today. "
                                      "Your calendar has 2 events, at 10:00 and 14:00.")
    monkeypatch.setattr(agenda, "EN", lambda: False)
    assert agenda.answer()["say"].startswith("Танд 1 яаралтай мессеж, School Manager-ийн 1 төлөвлөгөө болон")


def test_nothing_and_first_check():
    assert agenda.answer()["say"] == "Nothing is waiting for you. Your calendar is clear today."
    engine.STATE["last_run"] = None
    assert "still checking your mail" in agenda.answer()["say"]


def test_planner_sees_all_work(monkeypatch):
    item(1, "pending")
    tasks.add("Submit the report", day(-1))
    seen = {}

    def gen(model, prompt, **kw):
        seen["p"] = prompt
        return type("R", (), {"text": '{"type":"agenda","when":"today"}'})
    monkeypatch.setattr(brain, "gemini_key", lambda: "x")
    monkeypatch.setattr(brain, "_gen", gen)
    assert brain.plan_command("Надад өнөөдөр ямар ажлууд байгааг харуул", engine.commands(), [], engine.command_context())["type"] == "agenda"
    assert "Submit the report" in seen["p"] and "sum 1" in seen["p"]


@pytest.mark.parametrize("text,when", [("Надад өнөөдөр ямар ажлууд байгааг харуул", "today"), ("What do I have today?", "today"),
                                       ("What do I have this week", "week")])
def test_works_without_gemini(text, when):
    assert brain.plan_command(text, [], [], {}) == {"type": "agenda", "when": when}


# ---------- Аюулгүй байдлын мэйл ----------
@pytest.mark.parametrize("addr,subject,yes", [
    ("no-reply@accounts.google.com", "Security alert", True),
    ("security@facebookmail.com", "A passkey was added to your account", True),
    ("noreply@github.com", "[GitHub] A new sign in from Linux", True),
    ("no-reply@bank.mn", "Шинэ төхөөрөмжөөс нэвтэрлээ", True),
    ("noreply@bank.mn", "Transaction receipt", False),
    ("news@shop.mn", "New device sale: phones -50%", False),
    ("notifications@github.com", "Run failed: tests", False)])
def test_security_rule(addr, subject, yes):
    it = {"source": "gmail", "subject": subject, "snippet": "", "meta": {"from_addr": addr}}
    t = brain._security(it, {"category": "auto", "action": "mark_read"})
    assert (t["category"] == "urgent") is yes and (not yes or addr in t["reason"])


def test_old_security_mail_is_brought_back_once():
    item(1, "auto", subject="Security alert", meta={"from_addr": "no-reply@accounts.google.com"})
    item(2, "auto", subject="Newsletter")
    item(3, "read", subject="Security alert", meta={"from_addr": "no-reply@accounts.google.com"})
    assert asyncio.run(engine.rescan_security()) == 1
    assert [store.get(f"gmail:{i}")["status"] for i in (1, 2, 3)] == ["urgent", "auto", "read"]
    store.update("gmail:1", status="auto")
    assert asyncio.run(engine.rescan_security()) == 0 and learn.kv_get("security_rescan_v1")


# ---------- config.yaml ----------
CFG = '''# толгой
auto_actions: false          # тайлбар: хэвээр үлдэнэ
sources:
  # тайлбар
  gmail:
    enabled: true
  other_mail:
    - name: "A"
      enabled: true
tasks:
  enabled: "x"               # өөр enabled
'''


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    p = tmp_path / "config.yaml"
    p.write_text(CFG, encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_FILE", p)
    monkeypatch.setattr(config, "CFG", yaml.safe_load(CFG))
    return p


def test_set_existing_value_keeps_comment(cfg):
    config.set_config_value(["auto_actions"], True)
    assert cfg.read_text("utf-8") == CFG.replace("auto_actions: false          #", "auto_actions: true  #")
    assert config.CFG["auto_actions"] is True and (cfg.parent / "config.backup.yaml").read_text("utf-8") == CFG


def test_set_missing_nested_value(cfg):
    for on in (True, False, True):
        config.set_config_value(["sources", "app_notifications", "enabled"], on)
        d = yaml.safe_load(cfg.read_text("utf-8"))
        assert d["sources"].pop("app_notifications") == {"enabled": on} and d == yaml.safe_load(CFG)
    assert cfg.read_text("utf-8").count("app_notifications") == 1 and "# тайлбар" in cfg.read_text("utf-8")


def test_set_in_empty_file(cfg):
    cfg.write_text("", encoding="utf-8")
    config.set_config_value(["sources", "x", "enabled"], True)
    assert yaml.safe_load(cfg.read_text("utf-8")) == {"sources": {"x": {"enabled": True}}}


def test_strange_layout_is_left_alone(cfg):
    odd = "sources: {gmail: {enabled: true}}\n"
    cfg.write_text(odd, encoding="utf-8")
    with pytest.raises(Exception):
        config.set_config_value(["sources", "app_notifications", "enabled"], True)
    assert cfg.read_text("utf-8") == odd


def test_read_sorted_marks_and_can_be_undone(monkeypatch):
    calls = []
    box = type("B", (), {"apply_action": staticmethod(lambda it, a: calls.append(it["id"]))})
    monkeypatch.setattr(engine, "_connector", lambda s: box)
    monkeypatch.setitem(engine.CFG, "auto_actions", True)
    item(1, "auto")
    item(2, "pending")
    asyncio.run(engine.read_sorted())
    assert calls == ["gmail:1"] and store.get("gmail:1")["status"] == "auto_done" and store.get("gmail:2")["status"] == "pending"
