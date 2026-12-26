"""ملف الإعدادات في %APPDATA%\\Hatch\\settings.json.
لا يُحفظ فيه إيميل أو كلمة مرور أبداً: بيانات الدخول في keyring فقط."""
import copy
import json
import os
import sys

SERVICE = "hatch"             # keyring: login و seconds و camera:<id> (دخول الكاميرات)

DEFAULTS = {
    "hotkeys": {
        "open": "Ctrl+Alt+O",
        "close": "Ctrl+Alt+C",
        "stop": "Ctrl+Alt+S",
        "quarter": "Ctrl+Alt+Q",
        "half": "Ctrl+Alt+H",
    },
    "hotkeys_enabled": True,
    "autostart": False,
    "start_minimized": False,
    "notifications": True,
    "verify_move": True,          # تنبيه إذا الأمر وصل والحساس ما شاف الباب يتحرك
    "door_sound": True,           # صوت لما ينفتح الباب (ولما الباب ما يتحرك)
    "door_snapshots": True,       # لقطة من الكاميرا مع كل عملية في السجل
    "clip_on_outside_open": True, # فيديو 10 ث لما ينفتح الباب من برا البرنامج
    "away_mode": False,           # وضع الغياب: أي فتح من برا البرنامج = إنذار
    "door_light": True,           # نور الكاميرا يشتغل لما ينفتح الباب بالليل ويطفي لما ينقفل
    "night_lat": "",              # موقعك لوقت الغروب (فاضي = تقدير من المنطقة الزمنية)
    "night_lon": "",
    "min_interval": 1.0,          # ثواني بين أمرين مقبولين
    "alert_minutes": 10,          # تنبيه الفتح الطويل
    "full_open_seconds": None,    # من المعايرة
    "quarter_seconds": None,      # ثواني الربع يدوياً (None = من المعايرة)
    "half_seconds": None,         # ثواني النص يدوياً (None = من المعايرة)
    "view_mode": "main",          # وضع العرض: mini / main / wide
    "auto_layout": True,
    "camera_stats": False,        # سطر سرعة البث فوق كل كاميرا (لمعرفة سبب التقطيع)
    "camera_live_limit": False,   # True: البث يرجع صورة ثابتة بعد 3 دقائق. False: يبقى شغال
    "theme": "night",
    "language": "ar",             # الثيم: night / remote / keys
    "ui_scale": "auto",           # حجم الخط: "auto" (يكبر مع النافذة) أو نسبة ثابتة
    "window_places": {},
    "window_px": {},              # مكان النافذة ببكسل الشاشة الفعلي (ويندوز) لكل وضع
    "cameras": None,              # [{id, name, host, port, quality, enabled}] (None = من القديم)
    "camera_selected": None,      # id الكاميرا الظاهرة
    # الإصدار 2.5 (كاميرا وحدة): تُقرأ مرة وحدة لتعبئة "cameras"
    "camera_enabled": True,       # كاميرا المراقبة: صورة ثابتة، وبث مباشر بالضغط عليها
    "camera_host": "",                # IP الكاميرا، أو رابط rtsp:// كامل (فاضي = بدون كاميرا)
    "camera_port": 2020,          # منفذ ONVIF. إذا رُفض يجرب المنافذ المعروفة
    "camera_quality": "sub",      # sub = بث خفيف، main = أعلى جودة          # لكل وضع: [عرض، ارتفاع، x، y]
}
FORBIDDEN = {"email", "password", "login", "camera_user", "camera_password"}


OLD_SERVICE = "meross-garage"  # اسم keyring قبل Hatch (ينتقل مرة وحدة)
_moved = set()


def move_once(old, new):
    """ينقل مجلد البرنامج القديم للاسم الجديد مرة وحدة (لو الجديد مو موجود)."""
    if new in _moved:
        return
    _moved.add(new)
    if os.path.isdir(old) and not os.path.exists(new):
        try:
            os.rename(old, new)
        except OSError:
            pass                              # يبدأ بمجلد جديد، والقديم يبقى زي ما هو


def app_dir():
    base = os.environ.get("HATCH_HOME")
    if not base:
        root = os.environ.get("APPDATA") if sys.platform == "win32" else None
        root = root or os.path.expanduser("~")
        base = os.path.join(root, "Hatch")
        move_once(os.path.join(root, "Garage"), base)
    os.makedirs(base, exist_ok=True)
    return base


def migrate_keyring(keyring, cameras):
    """بيانات الدخول من keyring القديم (meross-garage) للجديد (hatch). القديم ينمسح بعد النسخ."""
    names = ["login", "seconds", "camera"] + [f"camera:{c.get('id')}" for c in cameras or []
                                              if isinstance(c, dict) and c.get("id")]
    names += [f"camera:{i}" for i in range(1, 9)]
    for name in dict.fromkeys(names):
        try:
            old = keyring.get_password(OLD_SERVICE, name)
        except Exception:
            continue
        if old is None:
            continue
        try:
            if keyring.get_password(SERVICE, name) is None:
                keyring.set_password(SERVICE, name, old)
            if keyring.get_password(SERVICE, name) is not None:
                keyring.delete_password(OLD_SERVICE, name)
        except Exception:
            pass


class Settings:
    def __init__(self, path=None):
        self.path = path or os.path.join(app_dir(), "settings.json")
        self.data = copy.deepcopy(DEFAULTS)
        self.load()

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                saved = json.load(f)
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            # ملف تالف: نحتفظ بنسخة ونكمل بالافتراضي
            try:
                os.replace(self.path, self.path + ".bad")
            except OSError:
                pass
            return
        if not isinstance(saved, dict):
            return
        for key, value in saved.items():
            if key in FORBIDDEN or key not in DEFAULTS:
                continue
            if key == "hotkeys" and isinstance(value, dict):
                self.data["hotkeys"].update(
                    {k: v for k, v in value.items() if k in DEFAULTS["hotkeys"]})
            else:
                self.data[key] = value

    def save(self):
        clean = {k: v for k, v in self.data.items() if k not in FORBIDDEN}
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(clean, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def __getitem__(self, key):
        return self.data[key]

    def __setitem__(self, key, value):
        if key in FORBIDDEN:
            raise KeyError("بيانات الدخول تُحفظ في keyring فقط")
        self.data[key] = value
