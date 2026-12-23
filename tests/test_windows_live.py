"""Жинхэнэ Windows программ (Notepad…) дээр: цонх, бичих, товчлуур, нэрээр дарах, аюулгүйн хориг. Зөвхөн Windows Python, TED_TEST_GUI=1 үед.
Тест өөрөө дэлгэц удирддаг тул өөрийн ажлын компьютер дээр бүү ажиллуул."""
import ctypes
import os
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32" or not os.environ.get("TED_TEST_GUI"), reason="needs a Windows desktop")
N = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def text(hwnd):
    from terre import winctl as c
    e = c.u32.FindWindowExW(c.w.HWND(hwnd), None, "Edit", None)
    b = ctypes.create_unicode_buffer(2000)
    c.u32.SendMessageW(c.w.HWND(e), 0x0D, 2000, b)
    return b.value


@pytest.fixture
def pad():
    from terre import winctl
    p = subprocess.Popen(["notepad"], **N)
    for _ in range(40):
        time.sleep(.25)
        if (a := winctl.active()) and a.exe == "notepad.exe":
            break
    yield a
    p.kill()
    time.sleep(.5)


def do(cmd):
    from terre import pc
    steps = pc.parse(cmd)
    assert steps, cmd
    r = pc.run(steps)
    time.sleep(.4)
    return r


def test_type_edit_and_close(pad):
    from terre import pc, winctl
    assert do("type Сайн байна уу, Ted 123!")["ok"] and text(pad.hwnd) == "Сайн байна уу, Ted 123!"
    assert do("select all and copy")["ok"] and do("press the end key and paste")["ok"]
    assert text(pad.hwnd) == "Сайн байна уу, Ted 123!" * 2
    assert do("new line")["ok"] and do("type мөр")["ok"] and text(pad.hwnd).endswith("\r\nмөр")
    r = do("close notepad")
    assert r["ok"] and ("not saved" in r["say"] or "Хадгалаагүй" in r["say"])
    assert do("click No")["ok"]                                  # “No” товчийг нэрээр нь
    end = time.time() + 8
    while winctl.u32.IsWindow(pad.hwnd) and time.time() < end:
        time.sleep(.2)
    assert not winctl.u32.IsWindow(pad.hwnd)
    assert "not open" in do("close notepad")["say"] and pc


def test_windows(pad):
    from terre import winctl
    q = subprocess.Popen(["winemine"], **N)
    try:
        time.sleep(2)
        assert winctl.active().exe == "winemine.exe"
        assert do("switch to notepad")["ok"] and winctl.active().hwnd == pad.hwnd
        assert do("switch window")["ok"] and winctl.active().exe == "winemine.exe"
        assert do("put notepad on the left")["ok"]
        r = winctl.w.RECT()
        winctl.u32.GetWindowRect(winctl.w.HWND(pad.hwnd), ctypes.byref(r))
        assert (r.left, r.right) == (0, 640) and winctl.active().hwnd == pad.hwnd
        assert do("maximize")["ok"] and winctl.u32.IsZoomed(pad.hwnd)
        assert do("minimize")["ok"] and winctl.active().exe == "winemine.exe"
    finally:
        q.kill()


def test_open_then_type():
    from terre import pc, winctl
    r = pc.run([{"do": "open", "what": "Notepad"}, {"do": "type", "text": "Hello"}])
    try:
        time.sleep(.5)
        a = winctl.active()
        assert r["ok"] and a.exe == "notepad.exe" and text(a.hwnd) == "Hello"
    finally:
        subprocess.run(["taskkill", "/f", "/im", "notepad.exe"], **N)


def test_never_types_in_a_command_window():
    from terre import winctl
    p = subprocess.Popen(["regedit"], **N)
    try:
        time.sleep(3)
        assert winctl.active().exe == "regedit.exe"
        assert "command windows" in do("type hello")["say"] and "command windows" in do("press enter")["say"] and "command windows" in do("click File")["say"]
    finally:
        p.kill()


def test_volume_and_screenshot(tmp_path):
    from terre import winctl
    winctl.volume(to=40)
    winctl.volume(by=10)
    winctl.mute(True)
