"""اختصارات كيبورد عامة عبر RegisterHotKey (بدون صلاحيات أدمن)."""
import ctypes
import sys
import threading

MODIFIERS = {"ctrl": 0x0002, "control": 0x0002, "alt": 0x0001,
             "shift": 0x0004, "win": 0x0008}
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
SPECIAL = {"space": 0x20, "enter": 0x0D, "home": 0x24, "end": 0x23,
           "pageup": 0x21, "pagedown": 0x22, "insert": 0x2D, "delete": 0x2E,
           "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27}


def parse(combo):
    """'Ctrl+Alt+O' -> (mods, vk). يرفع ValueError إذا الصيغة خطأ."""
    parts = [p.strip().lower() for p in str(combo).split("+") if p.strip()]
    if len(parts) < 2:
        raise ValueError(f"اختصار ناقص: {combo}")
    mods = 0
    for p in parts[:-1]:
        if p not in MODIFIERS:
            raise ValueError(f"مفتاح تعديل غير معروف: {p}")
        mods |= MODIFIERS[p]
    key = parts[-1]
    if len(key) == 1 and key.isalnum() and key.isascii():
        vk = ord(key.upper())
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x70 + int(key[1:]) - 1
    elif key in SPECIAL:
        vk = SPECIAL[key]
    else:
        raise ValueError(f"مفتاح غير معروف: {key}")
    return mods, vk


def normalize(combo):
    mods, vk = parse(combo)
    names = [n for n, bit in (("Ctrl", 2), ("Alt", 1), ("Shift", 4), ("Win", 8)) if mods & bit]
    key = str(combo).split("+")[-1].strip()
    key = key.upper() if len(key) == 1 else key.capitalize()
    return "+".join(names + [key])


class HotkeyManager:
    """يسجل الاختصارات في خيط له حلقة رسائل، ويستدعي callback(cmd) من ذلك الخيط."""

    def __init__(self, callback):
        self.callback = callback
        self.thread = None
        self.thread_id = None

    def start(self, mapping):
        """mapping: {cmd: 'Ctrl+Alt+O'}. يرجع قائمة الأخطاء (نص لكل اختصار فشل)."""
        self.stop()
        errors, parsed = [], []
        for cmd, combo in mapping.items():
            if not combo:
                continue
            try:
                parsed.append((cmd, combo, *parse(combo)))
            except ValueError as e:
                errors.append(f"{combo}: {e}")
        if sys.platform != "win32":
            return errors + ["الاختصارات العامة تعمل على ويندوز فقط"]
        ready = threading.Event()
        result = {}
        self.thread = threading.Thread(target=self._run, args=(parsed, ready, result),
                                       daemon=True, name="hotkeys")
        self.thread.start()
        ready.wait(5)
        return errors + result.get("errors", [])

    def _run(self, parsed, ready, result):
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self.thread_id = kernel32.GetCurrentThreadId()
        ids, errors = {}, []
        for i, (cmd, combo, mods, vk) in enumerate(parsed, start=1):
            if user32.RegisterHotKey(None, i, mods | MOD_NOREPEAT, vk):
                ids[i] = cmd
            else:
                errors.append(f"{combo}: محجوز من برنامج آخر")
        result["errors"] = errors
        ready.set()
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY and msg.wParam in ids:
                    try:
                        self.callback(ids[msg.wParam])
                    except Exception:
                        pass
        finally:
            for i in ids:
                user32.UnregisterHotKey(None, i)

    def stop(self):
        if self.thread and self.thread.is_alive() and self.thread_id:
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)
            self.thread.join(2)
        self.thread = None
        self.thread_id = None
