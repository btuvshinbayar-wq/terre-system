"""«Өнөөдөр ямар ажил байна вэ?» — мэйл, даалгавар, School Manager, календарийг НЭГТГЭЖ хариулна.

Хариултыг Gemini зохиодоггүй, өгөгдлөөс шууд угсарна: юу ч орхихгүй, тоо нь самбарынхтай үргэлж таарна.
Gemini зөвхөн асуулт нь энэ төрлийнх мөн эсэхийг таньдаг (brain.plan_command → {"type": "agenda"}).
"""
from . import engine, store, tasks
from .config import EN


def _s(n, word, many=None):
    return f"{n} {word if n == 1 else many or word + 's'}"


def sections(week=False):
    """[{key, title, go, items: [{text, sub}]}] — зөвхөн хоосон биш хэсгүүд, чухал нь эхэнд."""
    ag = (engine.STATE.get("sm_state") or {}).get("agenda") or {}
    open_ = [t for t in tasks.open_tasks() if t.get("days_left") is not None]
    late = [t for t in open_ if t["days_left"] < 0 and t["kind"] != "meeting"]
    today = [t for t in open_ if t["days_left"] == 0]
    soon = [t for t in open_ if 0 < t["days_left"] <= 7]

    def mail(status):
        return [{"text": i.get("summary") or i.get("subject") or "", "sub": i.get("sender") or ""} for i in store.by_status([status], 50)]

    def task(ts):
        return [{"text": t["title"], "sub": t.get("due") or ""} for t in ts]

    def plan(ps, key="startDate"):
        return [{"text": p.get("activity") or "", "sub": p.get(key) or p.get("startDate") or ""} for p in ps or []]
    en = EN()
    out = [
        ("urgent", "Urgent messages" if en else "Яаралтай мессеж", "mail", mail("urgent")),
        ("calendar", "Today's calendar" if en else "Өнөөдрийн календарь", "calendar",
         [{"text": e.get("title") or "", "sub": e.get("time") or ""} for e in engine.STATE.get("calendar") or []]),
        ("sm_today", "School Manager today" if en else "School Manager: өнөөдөр", "mail", plan(ag.get("today"))),
        ("tasks_today", "Tasks for today" if en else "Өнөөдрийн даалгавар", "tasks", task(today)),
        ("waiting", "Waiting for your reply" if en else "Таны хариу хүлээж буй", "mail", mail("pending")),
        ("tasks_late", "Overdue tasks" if en else "Хугацаа хэтэрсэн даалгавар", "tasks", task(late)),
        ("sm_late", "Overdue in School Manager" if en else "School Manager: хугацаа хэтэрсэн", "mail", plan(ag.get("overdue"), "endDate")),
    ]
    if week:
        out += [("tasks_soon", "Tasks in the next 7 days" if en else "7 хоногийн даалгавар", "tasks", task(soon)),
                ("sm_soon", "School Manager in the next 7 days" if en else "School Manager: ойрын 7 хоног", "mail", plan(ag.get("upcoming")))]
    return [{"key": k, "title": t, "go": g, "items": i} for k, t, g, i in out if i]


def _join(parts, last):
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + f" {last} " + parts[-1]


def answer(week=False):
    """{type, say, sections}. say нь дуугаар ч уншигдах тул товч, тоогоор; нэрс нь жагсаалтад."""
    secs = sections(week)
    n = {s["key"]: len(s["items"]) for s in secs}
    cal = [e for e in engine.STATE.get("calendar") or []]
    times = [e["time"] for e in cal if ":" in (e.get("time") or "")]
    say = []
    if EN():
        now_ = [x for x in (_s(n["urgent"], "urgent message") if "urgent" in n else "",
                            _s(n["sm_today"], "School Manager plan") if "sm_today" in n else "",
                            _s(n["tasks_today"], "task") + " due today" if "tasks_today" in n else "",
                            _s(n["waiting"], "message") + " waiting for your reply" if "waiting" in n else "") if x]
        late = [x for x in (_s(n["tasks_late"], "overdue task") if "tasks_late" in n else "",
                            _s(n["sm_late"], "overdue School Manager plan") if "sm_late" in n else "") if x]
        if now_:
            say.append("Today you have " + _join(now_, "and") + ".")
        if late:
            say.append(("You also have " if now_ else "You have ") + _join(late, "and") + ".")
        say.append(f"Your calendar has {_s(len(cal), 'event')}" + (f", at {_join(times[:5], 'and')}." if times else ".") if cal
                   else "Your calendar is clear today.")
        soon = [x for x in (_s(n["tasks_soon"], "task") if "tasks_soon" in n else "",
                            _s(n["sm_soon"], "School Manager plan") if "sm_soon" in n else "") if x]
        if soon:
            say.append("In the next seven days: " + _join(soon, "and") + ".")
        if not now_ and not late and not soon:
            say.insert(0, "Nothing is waiting for you.")
        if engine.STATE.get("last_run") is None:
            say.append("I am still checking your mail, so there may be more.")
    else:
        parts = [x for x in (f"{n['urgent']} яаралтай мессеж" if "urgent" in n else "",
                             f"School Manager-ийн {n['sm_today']} төлөвлөгөө" if "sm_today" in n else "",
                             f"өнөөдөр хугацаа нь дуусах {n['tasks_today']} даалгавар" if "tasks_today" in n else "",
                             f"таны хариу хүлээж буй {n['waiting']} мессеж" if "waiting" in n else "",
                             f"хугацаа хэтэрсэн {n['tasks_late']} даалгавар" if "tasks_late" in n else "",
                             f"School Manager-ийн хугацаа хэтэрсэн {n['sm_late']} ажил" if "sm_late" in n else "") if x]
        say.append("Танд " + _join(parts, "болон") + " байна." if parts else "Таныг хүлээж буй ажил алга.")
        say.append(f"Календарьт {len(cal)} үйл явдал байна." if cal else "Өнөөдрийн календарь хоосон.")
        soon = n.get("tasks_soon", 0) + n.get("sm_soon", 0)
        if soon:
            say.append(f"Ойрын 7 хоногт {soon} ажил байна.")
        if engine.STATE.get("last_run") is None:
            say.append("Мэйлийг шалгаж дуусаагүй байна.")
    return {"type": "agenda", "say": " ".join(say), "sections": secs}


def for_prompt():
    """Gemini-д өгөх товч хувилбар (“аль нь хамгийн хоцорсон бэ?” мэт нарийн асуултад)."""
    return {s["title"]: [f"{i['text'][:110]} ({i['sub']})" if i["sub"] else i["text"][:110] for i in s["items"][:8]]
            + ([f"… +{len(s['items']) - 8}"] if len(s["items"]) > 8 else []) for s in sections(week=True)}
