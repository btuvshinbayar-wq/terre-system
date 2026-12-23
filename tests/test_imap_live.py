"""Жинхэнэ IMAP сервер (localhost:9993, Gmail шиг хавтастай Dovecot) дээрх шалгалт. Сервер байхгүй бол алгасна."""
import asyncio
import imaplib
import socket
import ssl

import pytest

from terre import engine, journal, store
from terre.connectors import imap_mail as im

try:
    socket.create_connection(("127.0.0.1", 9993), 1).close()
except OSError:
    pytest.skip("Тестийн IMAP сервер алга", allow_module_level=True)


def conn():
    c = ssl._create_unverified_context()
    m = imaplib.IMAP4_SSL("localhost", 9993, ssl_context=c)
    m.login("me@gmail.test", "pw")
    return m


@pytest.fixture(autouse=True)
def server(monkeypatch):
    monkeypatch.setattr(im, "_imap", lambda acc: conn())
    m = conn()
    for f in ("INBOX", '"[Gmail]/Trash"', '"[Gmail]/Sent Mail"'):
        m.select(f)
        m.uid("STORE", "1:*", "+FLAGS", r"(\Deleted)")
        m.expunge()
    yield m
    m.logout()


def put(m, n, folder="INBOX", extra=""):
    raw = f"From: Bob <bob@x.mn>\r\nTo: me@gmail.test\r\nSubject: M{n}\r\nMessage-ID: <m{n}@x.mn>\r\n{extra}Date: Wed, 23 Dec 2026 10:00:00 +0800\r\n\r\nhi\r\n"
    assert m.append(folder, None, None, raw.encode())[0] == "OK"


def subjects(m, folder):
    m.select(folder, readonly=True)
    _, d = m.uid("FETCH", "1:*", "(FLAGS BODY.PEEK[HEADER.FIELDS (SUBJECT)])")
    return sorted((x[1].decode().split(":")[1].strip(), b"\\Seen" in x[0]) for x in d if isinstance(x, tuple))


def take():
    items = im.fetch_unread()
    for i in items:
        store.insert(i, {"category": "approve", "action": "none", "draft": ""}, "pending")
    return {i["subject"]: i["id"] for i in items}


def test_trash_and_undo(server):
    put(server, 1)
    put(server, 2)
    ids = take()
    asyncio.run(engine.trash(ids["M1"]))
    assert subjects(server, "INBOX") == [("M2", False)]
    assert subjects(server, '"[Gmail]/Trash"') == [("M1", False)]
    a = next(r for r in journal.recent(5) if r["can_undo"])
    asyncio.run(journal.undo(a["id"]))
    assert subjects(server, "INBOX") == [("M1", False), ("M2", False)] and subjects(server, '"[Gmail]/Trash"') == []
    assert store.get(ids["M1"])["status"] == "pending"
    assert all(store.exists(i["id"]) for i in im.fetch_unread())         # шинэ мэйл гэж андуурахгүй
    asyncio.run(engine.trash(ids["M1"]))                                  # шинэ UID-аар дахин устгаж болно
    assert subjects(server, "INBOX") == [("M2", False)]


def test_trash_of_missing_mail_changes_nothing(server):
    put(server, 1)
    ids = take()
    server.select("INBOX")
    server.uid("STORE", "1:*", "+FLAGS", r"(\Deleted)")
    server.expunge()
    with pytest.raises(RuntimeError):
        asyncio.run(engine.trash(ids["M1"]))
    assert store.get(ids["M1"])["status"] == "pending"


def test_handled_on_phone(server):
    for n in range(1, 6):
        put(server, n)
    ids = take()
    put(server, 90, '"[Gmail]/Sent Mail"', "In-Reply-To: <m1@x.mn>\r\n")  # M1: утаснаас хариулсан
    server.select("INBOX")
    uid = {s: i.rsplit(":", 1)[1] for s, i in ids.items()}
    server.uid("MOVE", uid["M2"], '"[Gmail]/All Mail"')                    # M2: архивласан
    server.uid("STORE", uid["M3"], "+FLAGS", r"(\Seen)")                   # M3: зөвхөн уншсан
    server.uid("STORE", uid["M4"], "+FLAGS", r"(\Answered)")               # M4: \Answered
    got = im.check_handled([store.get(i) for i in ids.values()])
    assert got == {ids["M1"]: "replied", ids["M2"]: "moved", ids["M4"]: "replied"}


def test_mark_read_unread(server):
    put(server, 1)
    ids = take()
    it = store.get(ids["M1"])
    im.mark_read(it)
    assert subjects(server, "INBOX") == [("M1", True)]
    im.mark_unread(it)
    assert subjects(server, "INBOX") == [("M1", False)]
