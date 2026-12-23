"""Үргэлжилсэн яриа (самбар, дуу) ба English coach."""
import array
import asyncio
import datetime
import json
import queue
import threading
import types

import pytest

from terre import brain, coach, config, engine, main, talk, wake

MARK, CLOSE, MEET = "Багшийн ирц тэмдэглэх", "Сарын цагийн тооцоо хаах", "Уулзалт товлох (Google Meet)"


@pytest.fixture
def ted(monkeypatch):
    """Хуурамч Gemini (хариуг дарааллаар нь), хуурамч School Manager, дуугаар хэлснийг бүртгэнэ."""
    from terre import actions
    from terre.connectors import school_manager as sm
    t = types.SimpleNamespace(replies=[], prompts=[], said=[], ran=[], opened=[])
    monkeypatch.setattr(engine, "commands", lambda: sm.commands() + actions.COMMANDS)
    monkeypatch.setattr(brain, "gemini_key", lambda: "x")

    def gen(model, prompt, **kw):
        t.prompts.append(prompt)
        return types.SimpleNamespace(text=json.dumps(t.replies.pop(0), ensure_ascii=False))
    monkeypatch.setattr(brain, "_gen", gen)

    async def run(name, params, who="Та"):
        t.ran.append((name, params))
        e = {"ok": True, "log": ["✓ Done"], "who": who}
        talk.ran(name, params, e)
        return e

    async def speak(text, **kw): t.said.append(text)

    async def transcribe(wav, mime="", short=False): return wav
    monkeypatch.setattr(engine, "run_command", run)
    monkeypatch.setattr(main.voice, "speak", speak)
    monkeypatch.setattr(main, "_transcribe", transcribe)
    monkeypatch.setattr(main, "_open_dashboard", lambda: t.opened.append(1))
    main._unanswered["on"] = False
    t.say = lambda text, more=False: asyncio.run(main._wake_command(text, more))
    return t


def macro(name, better="", tip="", say="", **params):
    return {"type": "macro", "macro": name, "params": params, "say": say, "better": better, "tip": tip}


# ---------- Санах ой ----------
def test_followup_sees_the_last_command(ted):
    ted.replies = [macro(MARK, teacher="Багш А", status="Өвчтэй"), macro(MARK, teacher="Багш А", status="Чөлөөтэй")]
    talk.plan("Mark teacher A as sick")
    assert "Өмнөх яриа" not in ted.prompts[0]
    talk.plan("no, on leave")
    assert "Эзэн: Mark teacher A as sick" in ted.prompts[1] and "teacher=Багш А, status=Өвчтэй" in ted.prompts[1]
    assert "хараахан хийгээгүй" in ted.prompts[1]


def test_memory_ends_after_a_while(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(talk.time, "time", lambda: clock[0])
    talk.add("Эзэн", "a")
    clock[0] += 800
    talk.add("TED", "b")
    assert len(talk.history()) == 2
    clock[0] += 901
    assert talk.history() == []
    talk.add("Эзэн", "c")
    assert talk.history() == ["Эзэн: c"]


@pytest.mark.parametrize("text,yes,no", [
    ("Yes.", 1, 0), ("yes please", 1, 0), ("Go ahead!", 1, 0), ("тийм", 1, 0), ("За, тэг", 1, 0), ("no", 0, 1), ("No, thanks", 0, 1),
    ("don't do it", 0, 1), ("үгүй ээ", 0, 1), ("no, for October", 0, 0), ("yes and also mark teacher A", 0, 0), ("nothing today?", 0, 0), ("", 0, 0)])
def test_yes_no(text, yes, no):
    assert (talk.is_yes(text), talk.is_no(text)) == (bool(yes), bool(no))


# ---------- Дуу ----------
def test_voice_runs_and_keeps_listening(ted):
    ted.replies = [macro(MARK, teacher="Багш А", status="Өвчтэй")]
    assert ted.say("mark teacher a as sick") is True
    assert ted.ran == [(MARK, {"teacher": "Багш А", "status": "Өвчтэй"})] and ted.said == ["Done."]
    assert engine.STATE["voice_plan"]["text"] == "mark teacher a as sick" and engine.STATE["voice_plan"]["plan"]["say"] == "Done."


def test_voice_asks_for_what_is_missing(ted):
    ted.replies = [macro(MARK, status="Өвчтэй"), macro(MARK, teacher="Багш А", status="Өвчтэй")]
    assert ted.say("mark a teacher as sick") is True
    assert ted.ran == [] and "Please tell me the teacher" in ted.said[0] and not ted.opened
    assert ted.say("teacher a", True) is True
    assert ted.ran[0][1]["teacher"] == "Багш А"


def test_no_answer_opens_the_dashboard(ted):
    ted.replies = [macro(MARK, status="Өвчтэй")]
    ted.say("mark a teacher as sick")
    assert ted.say(None, True) is False and ted.opened == [1]
    assert ted.say(None, True) is False and ted.opened == [1]


def test_closing_a_month_needs_yes(ted):
    ted.replies = [macro(CLOSE, month="2026-11")] * 3
    ted.say("close november")
    assert ted.ran == [] and ted.said[-1].endswith("Shall I do it?") and "2026-11" in ted.said[-1]
    ted.say("no thanks", True)
    assert ted.ran == []
    ted.say("yes", True)                                    # цуцалсны дараах "yes" юуг ч ажиллуулахгүй
    assert ted.ran == []
    ted.say("yes", True)
    assert ted.ran == [(CLOSE, {"month": "2026-11"})]


def test_commands_that_reach_other_people_are_never_run_by_voice(ted):
    ted.replies = [macro(MEET, title="Хурал", date="2027-01-05", time="15:00", attendees="a@b.mn"), {"type": "answer", "say": "Please press Run."}]
    ted.say("schedule a meeting")
    ted.say("yes", True)
    assert ted.ran == [] and ted.opened


def test_followup_off(ted, monkeypatch):
    monkeypatch.setitem(config.CFG, "voice", {"wake": {"followup": False}})
    ted.replies = [macro(CLOSE, month="2026-11")]
    ted.say("close november")
    assert ted.ran == [] and ted.opened == [1] and "dashboard" in ted.said[-1]


def test_other_speech_ends_the_talk(ted):
    assert ted.say("", True) is False and ted.said == [] and ted.prompts == []


def loud(n): return [array.array("h", [6000, -6000] * 800).tobytes()] * n
def quiet(n): return [bytes(3200)] * n


def test_wake_loop_listens_again_only_after_a_command(monkeypatch):
    monkeypatch.setattr(wake.time, "sleep", lambda s: None)
    monkeypatch.setattr(wake, "_beep", lambda *a: None)
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    q, calls, answers = queue.Queue(), [], [True, True, False]

    async def handler(wav, more=False):
        calls.append((wav is not None, more))
        r = answers.pop(0)
        for c in (quiet(3) + loud(5) + quiet(14)) if r else []:
            loop.call_later(.05, q.put, c)
        return r
    real = wake._record_command
    monkeypatch.setattr(wake, "_record_command", lambda q, wait=4: real(q, wait))
    wake._talk(q, b"x", loop, handler)
    assert calls == [(True, False), (True, True), (True, True)]       # гурав дахь нь тушаал биш → шууд болино
    loop.call_soon_threadsafe(loop.stop)


# ---------- Coach ----------
def test_correction_comes_with_the_plan(ted):
    ted.replies = [macro(MARK, better="Please mark teacher A as sick today.", tip="Use “mark … as”.", teacher="Багш А", status="Өвчтэй"),
                   {"type": "answer", "say": "ok", "better": "Check mail.", "tip": "x"},
                   {"type": "answer", "say": "ok", "better": "Show me my mail.", "tip": ""}]
    p = talk.plan("please today teacher A sick marking")
    assert p["coach"] == {"lang": "en", "better": "Please mark teacher A as sick today.", "tip": "Use “mark … as”."} and "better" not in p
    assert "coach" not in talk.plan("check mail")           # зөвхөн том үсэг, цэгийн ялгаа
    assert talk.plan("Мэйлээ харъя")["coach"]["lang"] == "mn"
    assert [m["front"] for m in coach.mine()] == ["Мэйлээ харъя", "please today teacher A sick marking"]
    w = coach.week()
    assert (w["en"], w["total"], w["fixed"], w["streak"]) == (2, 3, 1, 1)


def test_coach_off(ted, monkeypatch):
    monkeypatch.setitem(config.CFG, "coach", {"enabled": False})
    ted.replies = [{"type": "answer", "say": "ok"}]
    assert "coach" not in talk.plan("i want see mail") and '"better"' not in ted.prompts[0] and coach.week()["total"] == 0 and coach.badge() is None


def test_bank_and_daily_phrases():
    b = coach.bank()
    assert len(b) % coach.PER_DAY == 0 and len({" ".join(coach.words(p["en"])) for p in b}) == len(b)
    assert all(p["en"] and p["tip"] and coach.language(p["mn"]) == "mn" for p in b)
    d = datetime.date(2027, 1, 1)
    got = [p["en"] for i in range(len(b) // coach.PER_DAY) for p in coach.today(d + datetime.timedelta(days=i))]
    assert sorted(got) == sorted(p["en"] for p in b)


def test_practice_flow(monkeypatch):
    coach.today()
    q = coach.question()
    assert q["left"] == 3 and "correct" not in q and "back" not in q
    good = next(p["en"] for p in coach.bank() if p["mn"] == q["front"])
    assert good not in json.dumps(q, ensure_ascii=False)
    r = coach.check(q["id"], good.lower().replace("’", "'").rstrip("?."))
    assert r["result"] == "right" and r["left"] == 2
    q2 = coach.question()
    r2 = coach.check(q2["id"], "hello")
    assert r2["result"] == "wrong" and r2["left"] == 2 and any(not ok for _, ok in r2["words"])
    assert coach.question()["id"] not in (q["id"], q2["id"])         # буруу хариулсан нь сүүлд нь дахин ирнэ
    coach.accept(q2["id"])
    assert coach.question()["left"] == 1
    w = coach.week()
    assert (w["practised"], w["right"]) == (2, 2)
    tomorrow = config.now() + datetime.timedelta(days=1)
    monkeypatch.setattr(coach, "now", lambda: tomorrow)
    assert coach._due(50)[-1]["due"] <= tomorrow.date().isoformat() and len(coach._due(50)) == 3


@pytest.mark.parametrize("said,result", [("I am afraid I cannot make it tomorrow", "right"), ("i'm afraid i can't make it tomorrow", "right"),
                                         ("I am afraid I can not come tomorrow", "close"), ("sorry tomorrow no", "wrong"), ("", "wrong")])
def test_answers_are_checked_fairly(said, result):
    coach.record("маргааш чадахгүй", "I'm afraid I can't make it tomorrow.", "")
    assert coach.check(coach.mine()[0]["id"], said)["result"] == result


def test_api(monkeypatch):
    fastapi = pytest.importorskip("fastapi.testclient")
    c = fastapi.TestClient(main.app, headers={"x-terre-token": main.TOKEN})      # with-гүй: дэвсгэр ажлуудыг эхлүүлэхгүй
    d = c.get("/api/coach").json()
    assert d["enabled"] and len(d["phrases"]) == 3 and d["question"]["left"] == 3
    r = c.post(f"/api/coach/{d['question']['id']}/check", json={"text": "x"})
    assert r.json()["result"] == "wrong"
    assert c.post("/api/coach/99999/check", json={"text": "x"}).status_code == 400
