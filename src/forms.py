"""نصوص ثابتة والتحقق من نموذج الإعدادات. بدون أي واجهة (قابل للاختبار)."""
import re

import hotkeys
from camhub import MAX_CAMERAS
import i18n
import updater

HOTKEY_LABELS = [("open", "فتح"), ("close", "قفل"), ("stop", "إيقاف"),
                 ("quarter", "فتح ربع"), ("half", "فتح نصف")]

CALIBRATION_STEPS = ["تأكد أن الباب مقفل كاملاً.",
                     "اضغط «ابدأ»: يُرسل أمر الفتح ويبدأ العدّاد.",
                     "اضغط «انتهى» لحظة وصول الباب لآخره."]

TOGGLES = ["hotkeys_enabled", "notifications", "autostart", "start_minimized", "auto_layout", "camera_live_limit",
           "camera_stats", "verify_move", "door_sound", "door_snapshots",
           "clip_on_outside_open", "away_mode", "door_light"]
THEMES = ["night", "remote"]
QUALITIES = [("sub", "خفيفة (أسرع وأقل استهلاك)"), ("main", "عالية (أوضح وأثقل)")]
SCALES = [("auto", "تلقائي حسب حجم النافذة"), ("0.85", "صغير 85%"), ("1", "عادي 100%"),
          ("1.15", "كبير 115%"), ("1.3", "أكبر 130%"), ("1.5", "كبير جداً 150%"),
          ("1.75", "أكبر حجم 175%")]


def scale_value(text):
    """"auto" أو رقم من القائمة. أي شي ثاني = ValueError."""
    text = str(text).strip()
    if text == "auto":
        return "auto"
    for value, _ in SCALES[1:]:
        if text and abs(float(value) - _num(text)) < 1e-9:
            return float(value)
    raise ValueError("حجم الخط غير معروف")


def theme_value(text):
    """اسم ثيم من القائمة. أي شي ثاني = ValueError."""
    text = str(text or "").strip()
    if text not in THEMES:
        raise ValueError("الثيم غير معروف")
    return text


def _num(text):
    try:
        return float(text)
    except ValueError:
        raise ValueError("حجم الخط غير معروف")


def settings_form(settings):
    """قيم النموذج كما تظهر في نافذة الإعدادات."""
    s = settings
    return {
        "hotkeys": {cmd: s["hotkeys"].get(cmd, "") for cmd, _ in HOTKEY_LABELS},
        "labels": dict(HOTKEY_LABELS),
        "min_interval": f"{s['min_interval']:g}",
        "full_open_seconds": f"{s['full_open_seconds']:g}" if s["full_open_seconds"] else "",
        "quarter_seconds": f"{s['quarter_seconds']:g}" if s["quarter_seconds"] else "",
        "half_seconds": f"{s['half_seconds']:g}" if s["half_seconds"] else "",
        "alert_minutes": str(s["alert_minutes"]),
        "night_lat": str(s["night_lat"] or ""),
        "night_lon": str(s["night_lon"] or ""),
        "ui_scale": "auto" if s["ui_scale"] == "auto" else f"{s['ui_scale']:g}",
        "theme": s["theme"] if s["theme"] in THEMES else "night",
        "language": s["language"] if s["language"] in i18n.available() else "ar",
        "languages": list(i18n.available().items()),
        "scales": SCALES,
        "version": updater.version_text(),
        "qualities": QUALITIES,
        "max_cameras": MAX_CAMERAS,
        **{k: bool(s[k]) for k in TOGGLES},
    }


def validate_settings(form):
    """يتحقق من النموذج ويرجع قاموس التغييرات أو يرفع ValueError."""
    keys, seen = {}, {}
    for cmd, _ in HOTKEY_LABELS:
        text = str((form.get("hotkeys") or {}).get(cmd, "")).strip()
        if text:
            text = hotkeys.normalize(text)
            if text in seen:
                raise ValueError(f"الاختصار {text} مكرر")
            seen[text] = cmd
        keys[cmd] = text
    try:
        interval = float(form.get("min_interval"))
    except (TypeError, ValueError):
        raise ValueError("الفاصل بين الأوامر لازم يكون رقم")
    if not 0.3 <= interval <= 10:
        raise ValueError("الفاصل بين الأوامر من 0.3 إلى 10 ثواني")
    full = str(form.get("full_open_seconds") or "").strip()
    if full:
        try:
            full = round(float(full), 1)
        except ValueError:
            raise ValueError("زمن الفتح الكامل لازم يكون رقم")
        if not 3 <= full <= 120:
            raise ValueError("زمن الفتح الكامل من 3 إلى 120 ثانية")
    parts = {}
    for key, name in (("quarter_seconds", "الربع"), ("half_seconds", "النص")):
        text = str(form.get(key) or "").strip()
        if not text:
            parts[key] = None              # فاضي = من المعايرة
            continue
        try:
            value = round(float(text), 1)
        except ValueError:
            raise ValueError(f"ثواني {name} لازم تكون رقم")
        if not 1 <= value <= 120:
            raise ValueError(f"ثواني {name} من 1 إلى 120 ثانية")
        if full and value >= full:
            raise ValueError(f"ثواني {name} لازم تكون أقل من زمن الفتح الكامل ({full:g} ث)")
        parts[key] = value
    if parts["quarter_seconds"] and parts["half_seconds"] and \
            parts["half_seconds"] <= parts["quarter_seconds"]:
        raise ValueError("ثواني النص لازم تكون أكثر من ثواني الربع")
    try:
        alert = int(str(form.get("alert_minutes")).strip())
    except (TypeError, ValueError):
        raise ValueError("مدة التنبيه لازم تكون رقم صحيح بالدقائق")
    if not 0 <= alert <= 240:
        raise ValueError("مدة التنبيه من 0 إلى 240 دقيقة")
    coords = {}
    for key, name, lim in (("night_lat", "خط العرض", 90), ("night_lon", "خط الطول", 180)):
        text = str(form.get(key) or "").strip()
        if text:
            try:
                value = float(text)
            except ValueError:
                raise ValueError(f"{name} لازم يكون رقم، مثل 24.71")
            if not -lim <= value <= lim:
                raise ValueError(f"{name} من -{lim} إلى {lim}")
            text = f"{value:g}"
        coords[key] = text
    if bool(coords["night_lat"]) != bool(coords["night_lon"]):
        raise ValueError("اكتب خط العرض وخط الطول مع بعض، أو خلهم فاضيين")
    out = {"hotkeys": keys, "min_interval": interval, "full_open_seconds": full or None, **coords,
           "alert_minutes": alert, **parts,
           "ui_scale": scale_value(form.get("ui_scale", "auto")),
           "theme": theme_value(form.get("theme", "night")),
           "language": str(form.get("language") or "ar") if str(form.get("language") or "ar")
           in i18n.available() else "ar"}
    out.update({k: bool(form.get(k)) for k in TOGGLES})
    return out


def cameras_form(entries, login, light_login=lambda cid: ""):
    """قائمة الكاميرات للنموذج. كلمة المرور نفسها ما ترجع للصفحة أبداً."""
    out = []
    for e in entries:
        user, password = login(e["id"])
        out.append({"id": e["id"], "name": e["name"], "host": e["host"], "port": str(e["port"]),
                    "quality": e["quality"], "enabled": e["enabled"],
                    "user": user, "has_password": bool(password),
                    "light": e.get("light", False), "has_light_password": bool(light_login(e["id"]))})
    return out


HOST_RE = re.compile(r"^[A-Za-z0-9.\-]{1,253}$|^\[?[0-9A-Fa-f:]+\]?$")
URL_RE = re.compile(r"^(rtsps?|https?)://\S+$", re.I)


def validate_cameras(items, current, login, light_login=lambda cid: ""):
    """يرجع (القائمة الجديدة، {id: (user, password)} للدخول اللي تغير، [ids انحذفت]،
    {id: كلمة مرور النور} اللي تغيرت).
    id جديد للكاميرا الجديدة. كلمة المرور الفاضية = نفس المحفوظة."""
    if not isinstance(items, list):
        raise ValueError("قائمة الكاميرات غلط")
    if len(items) > MAX_CAMERAS:
        raise ValueError(f"أقصى عدد {MAX_CAMERAS} كاميرات")
    known = {e["id"] for e in current}
    used, entries, logins, names, lights = set(), [], {}, set(), {}
    next_id = max([int(i) for i in known if str(i).isdigit()] + [0]) + 1
    for n, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise ValueError("قائمة الكاميرات غلط")
        cid = str(item.get("id") or "")
        if cid not in known or cid in used:
            cid, next_id = str(next_id), next_id + 1
        used.add(cid)
        name = str(item.get("name") or "").strip()[:40] or f"كاميرا {n}"
        if name in names:
            raise ValueError(f"اسم الكاميرا «{name}» مكرر")
        names.add(name)
        host = str(item.get("host") or "").strip()
        if host and not URL_RE.match(host):
            if not HOST_RE.match(host):
                raise ValueError(f"{name}: العنوان لازم يكون IP مثل 192.168.1.50 أو رابط rtsp://")
            host = host.strip("[]")
        enabled = bool(item.get("enabled"))
        if enabled and not host:
            raise ValueError(f"{name}: اكتب عنوان الكاميرا (IP)، أو اطفها")
        try:
            port = int(str(item.get("port") or "2020").strip())
        except ValueError:
            raise ValueError(f"{name}: المنفذ لازم يكون رقم")
        if not 1 <= port <= 65535:
            raise ValueError(f"{name}: المنفذ من 1 إلى 65535")
        quality = item.get("quality") or "sub"
        if quality not in dict(QUALITIES):
            raise ValueError(f"{name}: جودة البث غير معروفة")
        light = bool(item.get("light"))
        light_pw = str(item.get("light_password") or "")[:200]
        old_light = light_login(cid) if cid in known else ""
        if light and not light_pw and not old_light:
            raise ValueError(f"{name}: اكتب كلمة مرور حساب التطبيق عشان نتحكم بالنور")
        if light and host and URL_RE.match(host):
            raise ValueError(f"{name}: النور يحتاج IP الكاميرا، مو رابط")
        if light_pw and light_pw != old_light:
            lights[cid] = light_pw
        entries.append({"id": cid, "name": name, "host": host, "port": port,
                        "quality": quality, "enabled": enabled, "light": light})
        change = login_change(item, login(cid) if cid in known else ("", ""))
        if change is not None:
            logins[cid] = change
    removed = sorted(known - used)
    return entries, logins, removed, lights


def login_change(item, current):
    """دخول كاميرا: None = بدون تغيير، أو (user, password).
    كلمة المرور الفاضية تعني «خلها مثل ما هي»، إلا إذا انشال اسم المستخدم."""
    user = str(item.get("user") or "").strip()[:100]
    password = str(item.get("password") or "")[:200]
    old_user, old_password = current
    if not password:
        if not user:
            return ("", "") if (old_user or old_password) else None
        password = old_password
    if (user, password) == (old_user, old_password):
        return None
    return (user, password)
