"""Windows-ийг удирдах доод давхарга: цонх, товчлуур, хулгана, дуу, программын жагсаалт, товч нэрээр нь дарах (UI Automation).

Нэмэлт сан хэрэггүй (ctypes). Энд ЗӨВХӨН гүйцэтгэнэ — юуг зөвшөөрөх, юунд "yes" асуухыг pc.py шийднэ.
"""
import ctypes
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time

log = logging.getLogger("terre.winctl")
IS_WIN = sys.platform == "win32"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

if IS_WIN:
    from ctypes import wintypes as w
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    PTR = ctypes.c_size_t
    for _f, _a, _r in (
            ("GetWindowTextW", [w.HWND, w.LPWSTR, ctypes.c_int], ctypes.c_int), ("GetClassNameW", [w.HWND, w.LPWSTR, ctypes.c_int], ctypes.c_int),
            ("GetWindowThreadProcessId", [w.HWND, ctypes.POINTER(w.DWORD)], w.DWORD), ("IsWindowVisible", [w.HWND], w.BOOL),
            ("IsIconic", [w.HWND], w.BOOL), ("IsWindow", [w.HWND], w.BOOL), ("IsZoomed", [w.HWND], w.BOOL), ("GetForegroundWindow", [], w.HWND),
            ("SetForegroundWindow", [w.HWND], w.BOOL), ("BringWindowToTop", [w.HWND], w.BOOL), ("ShowWindow", [w.HWND, ctypes.c_int], w.BOOL),
            ("PostMessageW", [w.HWND, w.UINT, PTR, PTR], w.BOOL), ("AttachThreadInput", [w.DWORD, w.DWORD, w.BOOL], w.BOOL),
            ("SetWindowPos", [w.HWND, w.HWND] + [ctypes.c_int] * 4 + [w.UINT], w.BOOL), ("MonitorFromWindow", [w.HWND, w.DWORD], w.HANDLE),
            ("GetMonitorInfoW", [w.HANDLE, ctypes.c_void_p], w.BOOL), ("GetWindowLongW", [w.HWND, ctypes.c_int], ctypes.c_long),
            ("SetCursorPos", [ctypes.c_int, ctypes.c_int], w.BOOL), ("LockWorkStation", [], w.BOOL), ("VkKeyScanW", [ctypes.c_wchar], ctypes.c_short)):
        getattr(u32, _f).argtypes, getattr(u32, _f).restype = _a, _r
    k32.OpenProcess.argtypes, k32.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
    k32.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
    k32.CloseHandle.argtypes = [w.HANDLE]

    class _KB(ctypes.Structure):
        _fields_ = [("wVk", w.WORD), ("wScan", w.WORD), ("dwFlags", w.DWORD), ("time", w.DWORD), ("dwExtraInfo", PTR)]

    class _MI(ctypes.Structure):
        _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("mouseData", w.DWORD), ("dwFlags", w.DWORD), ("time", w.DWORD), ("dwExtraInfo", PTR)]

    class _U(ctypes.Union):
        _fields_ = [("ki", _KB), ("mi", _MI)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", w.DWORD), ("u", _U)]
    u32.SendInput.argtypes, u32.SendInput.restype = [w.UINT, ctypes.POINTER(_INPUT), ctypes.c_int], w.UINT


def _dpi():
    """Дэлгэцийн 125%, 150% томруулалттай үед координат зөв байхын тулд энэ урсгалыг жинхэнэ пикселээр ажиллуулна."""
    try:
        f = u32.SetThreadDpiAwarenessContext
        f.argtypes, f.restype = [ctypes.c_void_p], ctypes.c_void_p
        f(-4) or f(-3)
    except (AttributeError, OSError):
        pass


# ======================= Цонх =======================
class Win:
    __slots__ = ("hwnd", "title", "exe", "cls")

    def __init__(self, hwnd, title, exe, cls):
        self.hwnd, self.title, self.exe, self.cls = hwnd, title, exe, cls

    @property
    def is_ted(self):
        return self.title in ("TED", "TED · Quick") and self.exe in ("msedge.exe", "chrome.exe", "")


def _text(fn, hwnd, n=512):
    b = ctypes.create_unicode_buffer(n)
    fn(hwnd, b, n)
    return b.value


def _exe(hwnd):
    pid = w.DWORD()
    u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = k32.OpenProcess(0x1000, False, pid.value)
    if not h:
        return ""
    try:
        b, n = ctypes.create_unicode_buffer(1024), w.DWORD(1024)
        return os.path.basename(b.value).lower() if k32.QueryFullProcessImageNameW(h, 0, b, ctypes.byref(n)) else ""
    finally:
        k32.CloseHandle(h)


def _cloaked(hwnd):
    """Windows 10/11 хаасан мэт боловч нуугдмал байлгадаг цонх (Settings г.м.)."""
    try:
        v = w.DWORD()
        return ctypes.windll.dwmapi.DwmGetWindowAttribute(w.HWND(hwnd), 14, ctypes.byref(v), 4) == 0 and bool(v.value)
    except (OSError, AttributeError):
        return False


def windows():
    """Нээлттэй цонхнууд, хамгийн дээрх нь эхэнд."""
    out = []

    def cb(hwnd, _):
        if u32.IsWindowVisible(hwnd) and not (u32.GetWindowLongW(hwnd, -20) & 0x80):     # WS_EX_TOOLWINDOW
            title = _text(u32.GetWindowTextW, hwnd)
            cls = _text(u32.GetClassNameW, hwnd)
            if title and cls not in ("Progman", "WorkerW", "Shell_TrayWnd") and not _cloaked(hwnd):
                out.append(Win(hwnd, title, _exe(hwnd), cls))
        return True
    proto = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    u32.EnumWindows(proto(cb), 0)
    return out


def active():
    """Тушаал хамаарах цонх: хамгийн дээрх, жижигрүүлээгүй, TED-ийнх биш цонх."""
    return next((x for x in windows() if not x.is_ted and not u32.IsIconic(x.hwnd)), None)


def focus(hwnd):
    if u32.IsIconic(hwnd):
        u32.ShowWindow(hwnd, 9)                      # SW_RESTORE
    for i in range(4):
        fg = u32.GetForegroundWindow()
        if fg == hwnd:
            return True
        # Windows дэвсгэр программд цонх урагш гаргахыг хориглодог: идэвхтэй урсгалд түр холбогдоно
        me, other = k32.GetCurrentThreadId(), u32.GetWindowThreadProcessId(fg, None) if fg else 0
        joined = bool(other and other != me and u32.AttachThreadInput(me, other, True))
        if i:
            _send(_key(0x12), _key(0x12, up=True))   # Alt: "хэрэглэгч сая товч дарсан" нөхцөл
        u32.BringWindowToTop(hwnd)
        u32.SetForegroundWindow(hwnd)
        if joined:
            u32.AttachThreadInput(me, other, False)
        time.sleep(.12)
    return u32.GetForegroundWindow() == hwnd


def close(hwnd):
    """Ердийн хаах (X товчтой адил): хадгалаагүй бол программ өөрөө асууна. Хүчээр хэзээ ч зогсоохгүй."""
    u32.PostMessageW(hwnd, 0x0010, 0, 0)


def show(hwnd, how):
    u32.ShowWindow(hwnd, {"minimize": 6, "maximize": 3, "restore": 9}[how])


def snap(hwnd, side):
    _dpi()
    class MI(ctypes.Structure):
        _fields_ = [("cb", w.DWORD), ("mon", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]
    m = MI(cb=ctypes.sizeof(MI))
    u32.GetMonitorInfoW(u32.MonitorFromWindow(hwnd, 2), ctypes.byref(m))
    r, half = m.work, (m.work.right - m.work.left) // 2
    if u32.IsZoomed(hwnd) or u32.IsIconic(hwnd):
        u32.ShowWindow(hwnd, 9)
    u32.SetWindowPos(hwnd, None, r.left + (half if side == "right" else 0), r.top, half, r.bottom - r.top, 0x0004 | 0x0010)


# ======================= Товчлуур, хулгана =======================
VK = {"enter": 0x0D, "return": 0x0D, "tab": 0x09, "escape": 0x1B, "esc": 0x1B, "space": 0x20, "backspace": 0x08, "delete": 0x2E, "insert": 0x2D,
      "home": 0x24, "end": 0x23, "page up": 0x21, "page down": 0x22, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
      "ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "windows": 0x5B, "print screen": 0x2C,
      "volume mute": 0xAD, "volume down": 0xAE, "volume up": 0xAF, "next track": 0xB0, "previous track": 0xB1, "stop media": 0xB2, "play pause": 0xB3,
      "plus": 0xBB, "minus": 0xBD, **{f"f{i}": 0x6F + i for i in range(1, 13)}}
_EXT = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x2C} | set(range(0xAD, 0xB4))


def _key(vk=0, scan=0, up=False):
    f = (2 if up else 0) | (4 if scan else 0) | (1 if vk in _EXT else 0)
    return _INPUT(1, _U(ki=_KB(vk, scan, f, 0, 0)))


def _send(*inputs):
    a = (_INPUT * len(inputs))(*inputs)
    if u32.SendInput(len(inputs), a, ctypes.sizeof(_INPUT)) != len(inputs):
        raise RuntimeError("Windows blocked the keyboard input")


def vk_of(name):
    name = name.strip().lower()
    if name in VK:
        return VK[name]
    if len(name) == 1 and name.isascii() and name.isalnum():
        return ord(name.upper())
    return None


def press(combo, times=1):
    """"ctrl+shift+t", "enter", "volume up"… """
    vks = [vk_of(p) for p in combo.lower().split("+")]
    if None in vks:
        raise ValueError(f"unknown key: {combo}")
    for _ in range(times):
        _send(*[_key(v) for v in vks], *[_key(v, up=True) for v in reversed(vks)])
        if times > 1:
            time.sleep(.004)


def type_text(text, newline="enter"):
    """Ямар ч хэлний текстийг идэвхтэй цонхонд бичнэ (гарын хэлний тохиргооноос хамаарахгүй)."""
    for i, line in enumerate(text.replace("\r\n", "\n").split("\n")):
        if i:
            press(newline)
        raw = line.encode("utf-16-le")
        units = [int.from_bytes(raw[k:k + 2], "little") for k in range(0, len(raw), 2)]
        for k in range(0, len(units), 40):
            _send(*[x for c in units[k:k + 40] for x in (_key(scan=c), _key(scan=c, up=True))])
            time.sleep(.012)


def click_at(x, y, button="left", times=1):
    _dpi()
    u32.SetCursorPos(int(x), int(y))
    time.sleep(.05)
    d, u = (0x0008, 0x0010) if button == "right" else (0x0002, 0x0004)
    for _ in range(times):
        _send(_INPUT(0, _U(mi=_MI(0, 0, 0, d, 0, 0))), _INPUT(0, _U(mi=_MI(0, 0, 0, u, 0, 0))))
        time.sleep(.06)


def scroll(notches):
    """+ дээш, - доош. Хулганы заагчийг идэвхтэй цонхны дунд аваачна (гүйлгэлт заагчийн доорх цонхонд очдог)."""
    _dpi()
    h = u32.GetForegroundWindow()
    r = w.RECT()
    if h and u32.GetWindowRect(w.HWND(h), ctypes.byref(r)):
        u32.SetCursorPos((r.left + r.right) // 2, (r.top + r.bottom) // 2)
        time.sleep(.03)
    for _ in range(abs(notches)):
        _send(_INPUT(0, _U(mi=_MI(0, 0, (120 if notches > 0 else -120) & 0xFFFFFFFF, 0x0800, 0, 0))))
        time.sleep(.012)


# ======================= Систем =======================
def _endpoint():
    """Идэвхтэй чанга яригчийн IAudioEndpointVolume."""
    V, enum, dev, vol = ctypes.c_void_p, ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    ole = ctypes.WinDLL("ole32")
    ole.CoInitializeEx(None, 0)
    ole.CoCreateInstance.argtypes = [V, V, w.DWORD, V, V]
    if ole.CoCreateInstance(ctypes.byref(_Guid("bcde0395-e52f-467c-8e3d-c4579291692e")), None, 23,
                            ctypes.byref(_Guid("a95664d2-9614-4f35-a746-de8db63617e6")), ctypes.byref(enum)) or not enum:
        raise OSError("no audio service")
    if _com(enum, 4, ctypes.c_int, ctypes.c_int, V)(0, 1, ctypes.byref(dev)) or not dev:
        raise OSError("no speakers")
    if _com(dev, 3, V, w.DWORD, V, V)(ctypes.byref(_Guid("5cdf2c82-841e-4546-9722-0cf74078229a")), 23, None, ctypes.byref(vol)) or not vol:
        raise OSError("no volume control")
    return vol


def volume(to=None, by=None):
    """Дууны хэмжээ: яг хэмжээ (to) эсвэл нэмж, хасах (by). Шинэ хэмжээг буцаана."""
    try:
        v, now = _endpoint(), ctypes.c_float()
        _com(v, 9, ctypes.c_void_p)(ctypes.byref(now))
        new = max(0, min(100, to if to is not None else round(now.value * 100) + by))
        if _com(v, 7, ctypes.c_float, ctypes.c_void_p)(new / 100, None):
            raise OSError("volume")
        if new:
            _com(v, 14, ctypes.c_int, ctypes.c_void_p)(0, None)      # чимээгүй байсан бол нээнэ
        return new
    except OSError as e:
        log.info("Дууны хэмжээ: %s — товчлуураар", e)
        if to is not None:
            press("volume down", 50)                                 # Windows товчоор 2%-ийн алхамтай
            press("volume up", round(max(0, min(100, to)) / 2))
        else:
            press("volume up" if by > 0 else "volume down", max(1, abs(by) // 2))
        return to


def mute(on):
    try:
        if _com(_endpoint(), 14, ctypes.c_int, ctypes.c_void_p)(int(on), None) < 0:
            raise OSError("mute")
    except OSError:
        press("volume mute")


def battery():
    """(хувь, цэнэглэж байгаа эсэх) эсвэл None (суурин компьютер)."""
    class PS(ctypes.Structure):
        _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("pct", ctypes.c_ubyte), ("r", ctypes.c_ubyte), ("a", w.DWORD), ("b", w.DWORD)]
    p = PS()
    return (p.pct, p.ac == 1) if k32.GetSystemPowerStatus(ctypes.byref(p)) and p.pct <= 100 else None


def lock():
    u32.LockWorkStation()


def sleep():
    ctypes.windll.powrprof.SetSuspendState(0, 0, 0)


def shutdown(kind):
    args = {"shutdown": ["/s", "/t", "30"], "restart": ["/r", "/t", "30"], "sign out": ["/l"], "cancel": ["/a"]}[kind]
    subprocess.run(["shutdown", *args], creationflags=NO_WINDOW, timeout=15)


def _ps(script, timeout=25):
    from .desktop import _powershell
    r = subprocess.run([_powershell(), "-NoProfile", "-NonInteractive", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + script],
                       capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
    return r.stdout.decode("utf-8", "ignore").strip()


def brightness(change=None, to=None):
    """Зөөврийн компьютерийн дэлгэц. Гадаад дэлгэц дэмждэггүй — тэгвэл None."""
    now = _ps("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -ErrorAction SilentlyContinue | Select-Object -First 1).CurrentBrightness")
    if not now.isdigit():
        return None
    v = max(5, min(100, to if to is not None else int(now) + change))
    _ps(f"Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods | Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1;Brightness={v}}} | Out-Null")
    return v


def screenshot(path):
    from PIL import ImageGrab
    ImageGrab.grab(all_screens=True).save(path)


# ======================= Программууд =======================
_apps, _apps_lock, _apps_at = [], threading.Lock(), 0.0
_JUNK = re.compile(r"uninstall|readme|read me|help|manual|documentation|release notes|website|web site|license|report a|repair|устгах", re.I)


def _scan_links():
    out = {}
    for root in (os.path.expandvars(r"%ProgramData%\Microsoft\Windows\Start Menu\Programs"), os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs")):
        for dp, _, fn in os.walk(root):
            for f in fn:
                n, e = os.path.splitext(f)
                if e.lower() in (".lnk", ".url", ".appref-ms") and not _JUNK.search(n):
                    out.setdefault(n, os.path.join(dp, f))
    return out


def _store_apps():
    """Microsoft Store-ийн болон бүх Start цэсийн программ (Calculator, Photos… ердийн .lnk-гүй)."""
    try:
        rows = json.loads(_ps("Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress") or "[]")
        return {r["Name"]: "shell:AppsFolder\\" + r["AppID"] for r in (rows if isinstance(rows, list) else [rows])
                if r.get("Name") and not _JUNK.search(r["Name"]) and not r["AppID"].lower().startswith("http")}
    except Exception as e:
        log.info("Start apps: %s", e)
        return {}


def apps(refresh=False):
    """[(нэр, эхлүүлэх зам)]. Өдөрт нэг удаа шинэчилнэ."""
    global _apps_at
    with _apps_lock:
        if IS_WIN and (refresh or not _apps or time.time() - _apps_at > 86400):
            found = {**_store_apps(), **_scan_links()}
            _apps[:] = sorted(found.items(), key=lambda x: x[0].lower())
            _apps_at = time.time()
        return list(_apps)


def launch(target):
    if target.startswith("shell:"):
        subprocess.Popen(["explorer.exe", target])
    else:
        os.startfile(target)


# ======================= Товч, холбоосыг НЭРЭЭР нь дарах (UI Automation) =======================
def _com(ptr, index, *argtypes):
    """COM объектын vtable дахь index-р функц."""
    vt = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return lambda *a: ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vt[index])(ptr, *a)


class _Guid(ctypes.Structure):
    _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]

    def __init__(self, s):
        import uuid
        ctypes.memmove(ctypes.byref(self), uuid.UUID(s).bytes_le, 16)


class _Variant(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort), ("val", ctypes.c_void_p), ("pad", ctypes.c_void_p)]


def _automation():
    ole = ctypes.WinDLL("ole32")
    ole.CoInitializeEx(None, 0)
    p = ctypes.c_void_p()
    ole.CoCreateInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p, w.DWORD, ctypes.c_void_p, ctypes.c_void_p]
    hr = ole.CoCreateInstance(ctypes.byref(_Guid("ff48dba4-60ef-4201-aa87-54103eef594e")), None, 1,
                              ctypes.byref(_Guid("30cbe57d-d9d0-452a-ab13-7ac5ac4825ee")), ctypes.byref(p))
    if hr or not p:
        raise RuntimeError(f"UI Automation: {hr & 0xFFFFFFFF:#x}")
    return p


def _bstr(fn, *a):
    ole = ctypes.WinDLL("oleaut32")
    ole.SysFreeString.argtypes = [ctypes.c_void_p]
    s = ctypes.c_void_p()
    if fn(ctypes.byref(s), *a) or not s:
        return ""
    v = ctypes.wstring_at(s)
    ole.SysFreeString(s)
    return v


def _elements(hwnd, name):
    """Цонхон дотор name-ийг агуулсан элементүүд: [(нэр, заагч)]."""
    au, root, cond, arr, V = _automation(), ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p
    if _com(au, 6, w.HWND, V)(hwnd, ctypes.byref(root)) or not root:
        return []
    ole = ctypes.WinDLL("oleaut32")
    ole.SysAllocString.argtypes, ole.SysAllocString.restype = [ctypes.c_wchar_p], ctypes.c_void_p
    var = _Variant(vt=8, val=ole.SysAllocString(name))
    for flags in (3, 1):              # том/жижиг үсэг хамаагүй + хэсэгчлэн (Windows 10 1809+), үгүй бол яг нэрээр
        if _com(au, 24, ctypes.c_int, _Variant, ctypes.c_int, V)(30005, var, flags, ctypes.byref(cond)) == 0 and cond:
            break
    else:
        return []
    if _com(root, 6, ctypes.c_int, V, V)(4, cond, ctypes.byref(arr)) or not arr:
        return []
    n = ctypes.c_int()
    _com(arr, 3, V)(ctypes.byref(n))
    out = []
    for i in range(min(n.value, 60)):
        e = ctypes.c_void_p()
        if _com(arr, 4, ctypes.c_int, V)(i, ctypes.byref(e)) == 0 and e:
            out.append((_bstr(_com(e, 23, V)), e))
    return out


def _flag(e, index):
    b = ctypes.c_int()
    return _com(e, index, ctypes.c_void_p)(ctypes.byref(b)) == 0 and bool(b.value)


def _children(hwnd, want):
    """Хуучин маягийн (Win32) цонхны товчнууд: [(нэр, цонх)]."""
    out = []

    def cb(h, _):
        t = _text(u32.GetWindowTextW, h).replace("&", "")
        if t and want in t.lower() and u32.IsWindowVisible(h):
            out.append((t, h))
        return True
    proto = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    u32.EnumChildWindows(w.HWND(hwnd), proto(cb), 0)
    return out


def find(hwnd, name):
    """Дэлгэц дээр харагдаж буй, хамгийн тохирох элемент → (нэр, төвийн x, y)."""
    _dpi()
    want, best = " ".join(name.lower().split()), None

    def offer(label, r, enabled):
        nonlocal best
        if r.right <= r.left or r.bottom <= r.top:
            return
        lab = " ".join(label.lower().replace("&", "").split())
        whole = bool(re.search(r"(?<!\w)" + re.escape(want) + r"(?!\w)", lab))     # "no" ≠ "notes"
        if not whole and len(want) < 4:
            return
        score = (lab != want, not whole, not enabled, not lab.startswith(want), len(lab))
        if best is None or score < best[0]:
            best = (score, (label.replace("&", ""), (r.left + r.right) // 2, (r.top + r.bottom) // 2))
    for label, e in _elements(hwnd, name):
        r = w.RECT()
        if not _flag(e, 38) and _com(e, 43, ctypes.c_void_p)(ctypes.byref(r)) == 0:
            offer(label, r, _flag(e, 28))
        _com(e, 2)()                                # Release
    if best is None or best[0][0]:
        for label, h in _children(hwnd, want):
            r = w.RECT()
            u32.GetWindowRect(w.HWND(h), ctypes.byref(r))
            offer(label, r, bool(u32.IsWindowEnabled(w.HWND(h))))
    return best[1] if best else None


def _in_thread(fn, seconds, default=None):
    """UI Automation хариу өгөхгүй программаас болж TED-ийг гацаахгүй."""
    box = {}

    def run():
        try:
            box["v"] = fn()
        except Exception as e:
            box["e"] = e
            log.info("UI Automation: %s", e)
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(seconds)
    return box.get("v", default)


def click_name(hwnd, name, times=1, button="left"):
    """Цонхон дээрх товч, холбоос, цэсийг нэрээр нь дарна. Дарсан элементийн нэр эсвэл None."""
    def go():
        for attempt in range(2):
            hit = find(hwnd, name)
            if hit:
                click_at(hit[1], hit[2], button, times)
                return hit[0]
            time.sleep(.7)                          # Chrome/Edge анх асуухад элементүүдээ бэлдэж амждаггүй
        return None
    return _in_thread(go, 12)


def password_focused():
    """Заагч нууц үгийн талбарт байгаа эсэх."""
    def go():
        e = ctypes.c_void_p()
        if _com(_automation(), 8, ctypes.c_void_p)(ctypes.byref(e)) or not e:
            return False
        return _flag(e, 35)
    return bool(_in_thread(go, 3, False))
