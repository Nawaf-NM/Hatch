"""نور الكاميرا (الكشاف): يشتغل لما ينفتح الباب بالليل ويطفي لما ينقفل، وزر 💡 على الكاميرا.

الاتصال بالكاميرا على شبكة البيت مباشرة (بدون سحابة وبدون فتح أي منفذ)، وكل طلب في خيط
خاص عشان ما يعلق البرنامج. أي خطأ هنا ما يأثر على الباب أبداً: النور شي إضافي.
الأمر نفسه «شغّل» أو «طفّ» (مو «اعكس»)، فإرساله مرتين ما يغير شي.
"""
import datetime
import math
import queue
import re
import threading
import time

LIGHT_USER = "admin"              # حساب التحكم في الكاميرا مع كلمة مرور حساب التطبيق


AUTH_PAUSE = 15 * 60               # بعد كلمة مرور غلط: ما نحاول تلقائياً مع الباب (عشان ما تقفل الكاميرا)


class LightError(Exception):
    """kind: auth / locked / network / unsupported / other. wait: ثواني القفل من الكاميرا."""

    def __init__(self, text, kind="other", wait=0):
        super().__init__(text)
        self.kind, self.wait = kind, wait


class SpotLight:
    """التحكم بالكشاف عن طريق مكتبة pytapo (تنحمّل أول ما نحتاجها).
    الكاميرات تختلف، فنجرب الطرق بالترتيب ونتذكر اللي اشتغلت:
    - reverse: نقرأ حالة الكشاف، ونعكسها بس لو تختلف عن المطلوب (مثل C325WB).
    - whitelamp: «شغّل الكشاف بالقوة».
    - floodlight: كاميرات الكشاف الكبير."""

    WAYS = ("reverse", "whitelamp", "floodlight")

    def __init__(self, host, password):
        self.host, self.password, self._cam, self.way = host, password, None, None

    def _camera(self):
        if self._cam is None:
            from pytapo import Tapo
            self._cam = Tapo(self.host, LIGHT_USER, self.password, self.password,
                             printWarnInformation=False)
        return self._cam

    def _status(self):
        """حالة الكشاف الفعلية من الكاميرا (True شغال)."""
        data = self._camera().getWhitelampStatus()
        value = _find(data, "status")
        if value is None:
            raise KeyError("status")
        return str(value) not in ("0", "off", "False")

    def _do(self, way, on):
        cam = self._camera()
        if way == "reverse":
            if self._status() != bool(on):      # «اعكس» بس لو لازم: الطلب مرتين ما يعكسه مرتين
                cam.reverseWhitelampStatus()
        elif way == "whitelamp":
            cam.setForceWhitelampState(bool(on))
        else:
            cam.manualFloodlightOp(bool(on))

    def _run(self, fn):
        ways = (self.way,) if self.way else self.WAYS
        first = None
        for way in ways:
            try:
                result = fn(way)
                self.way = way
                return result
            except Exception as e:
                if not _unsupported(e):          # كلمة مرور أو اتصال: الطريقة الثانية ما بتفرق
                    first = e
                    break
                first = first or e
        self._cam = None                         # المرة الجاية نتصل من جديد
        if self.way and _unsupported(first):
            self.way = None
        raise LightError(_reason(first, self.password), _kind(first), _wait(first))

    def set(self, on):
        self._run(lambda way: self._do(way, on))

    def get(self):
        """الحالة الفعلية لو الكاميرا تعطيها، وإلا None."""
        def read(way):
            return self._status() if way == "reverse" else None
        return self._run(read)


def _find(data, key):
    if isinstance(data, dict):
        if key in data:
            return data[key]
        for v in data.values():
            found = _find(v, key)
            if found is not None:
                return found
    return None


def _unsupported(e):
    text = str(e)
    low = text.lower()
    return any(k in text for k in ("-40106", "-40210", "-40209", "-40105")) or \
        "not supported" in low or "unsupported" in low or "does not exist" in low or \
        "keyerror" in low or isinstance(e, (KeyError, AttributeError))


def _wait(e):
    m = re.search(r"try again in (\d+)", str(e), re.I)
    return int(m.group(1)) if m else 0


def _kind(e):
    low = str(e).lower()
    if "suspension" in low or "-40404" in low:
        return "locked"
    if "invalid authentication" in low or "-40401" in low or "password" in low or "auth" in low:
        return "auth"
    if any(k in low for k in ("timed out", "timeout", "unreachable", "refused", "max retries")):
        return "network"
    return "unsupported" if _unsupported(e) else "other"


def _detail(e, password=""):
    """نص الخطأ الأصلي مختصر (للسجل، عشان نعرف السبب)، بدون كلمة المرور."""
    text = " ".join(str(e).split())
    if password:
        text = text.replace(password, "***")
    return f"{type(e).__name__}: {text}"[:160]


def _reason(e, password=""):
    text = str(e)
    low = text.lower()
    if "suspension" in low or "-40404" in text:
        mins = max(1, -(-_wait(e) // 60)) if _wait(e) else 0
        return (f"الكاميرا وقفت الدخول مؤقتاً بعد محاولات كثيرة، جرّب بعد {mins} دقيقة" if mins
                else "الكاميرا وقفت الدخول مؤقتاً بعد محاولات كثيرة، جرّب بعد شوي")
    if "invalid authentication" in low or "-40401" in text or "password" in low or "auth" in low:
        return "كلمة مرور حساب التطبيق غلط، أو الكاميرا تحتاج تفعيل «التوافق مع الأطراف الثالثة»"
    if "timed out" in low or "timeout" in low or "unreachable" in low or "refused" in low \
            or "max retries" in low:
        return "الكاميرا ما ردت"
    if _unsupported(e):
        return f"الكاميرا ما تدعم التحكم بالنور ({_detail(e, password)})"
    return f"ما قدرت أتحكم بالنور ({_detail(e, password)})"


# ---------------- الليل: من وقت الغروب والشروق ----------------
def sun_times(day, lat, lon, tz_hours):
    """(الشروق، الغروب) بالساعات المحلية لليوم المعطى (معادلات NOAA المبسطة).
    None لو الشمس ما تغرب أو ما تطلع (قرب القطبين)."""
    n = day.timetuple().tm_yday
    g = 2 * math.pi / 365 * (n - 1)
    eqt = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                    - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    phi = math.radians(lat)
    cos_h = (math.cos(math.radians(90.833)) / (math.cos(phi) * math.cos(decl))
             - math.tan(phi) * math.tan(decl))
    if not -1 <= cos_h <= 1:
        return None
    h = math.degrees(math.acos(cos_h))
    noon = 720 - 4 * lon - eqt + tz_hours * 60          # دقائق من منتصف الليل
    return (noon - 4 * h) / 60, (noon + 4 * h) / 60


def local_offset_hours(now=None):
    now = now or datetime.datetime.now().astimezone()
    off = now.utcoffset()
    return off.total_seconds() / 3600 if off else 0.0


def place(lat, lon, now=None):
    """الموقع للغروب: من الإعدادات، وإلا تقدير من المنطقة الزمنية (خط الطول) وخط عرض 24."""
    try:
        lat, lon = float(lat), float(lon)
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            return lat, lon
    except (TypeError, ValueError):
        pass
    return 24.0, max(-180.0, min(180.0, local_offset_hours(now) * 15))


def is_night(now=None, lat=None, lon=None, margin_minutes=20):
    """الليل = قبل الشروق بـ margin أو بعد الغروب بـ margin قبل (يبدأ النور مع الغبشة)."""
    now = now or datetime.datetime.now().astimezone()
    la, lo = place(lat, lon, now)
    times = sun_times(now.date(), la, lo, local_offset_hours(now))
    if times is None:
        return now.month in (11, 12, 1, 2) if la > 0 else now.month in (5, 6, 7, 8)
    rise, sset = times
    hour = now.hour + now.minute / 60 + now.second / 3600
    m = margin_minutes / 60
    return hour < rise + m or hour >= sset - m


# ---------------- مدير النور لكل الكاميرات ----------------
class Lights:
    """state لكل كاميرا: on (True/False/None ما نعرف)، busy، error، auto (شغّلناه مع الباب)."""

    def __init__(self, post, log, factory=None, spawn=None, clock=time.monotonic):
        self.post, self.log, self.clock = post, log, clock
        self.factory = factory or SpotLight
        self.spawn = spawn or self._queue           # الطلبات بالترتيب: «شغّل» ثم «طفّ» ما تتعاكس
        self._jobs = None
        self.clients = {}          # id → (host, password, client)
        self.state = {}
        self.on_change = lambda: None

    def _queue(self, fn):
        if self._jobs is None:
            self._jobs = queue.Queue()
            threading.Thread(target=self._worker, daemon=True, name="camlight").start()
        self._jobs.put(fn)

    def _worker(self):
        while True:
            fn = self._jobs.get()
            try:
                fn()
            except Exception:
                pass

    def configure(self, cams):
        """cams: [(id, host, password)] للكاميرات اللي نورها مفعّل."""
        keep = set()
        for cid, host, password in cams:
            keep.add(cid)
            old = self.clients.get(cid)
            if not old or old[:2] != (host, password):
                self.clients[cid] = (host, password, self.factory(host, password))
                self.state[cid] = {"on": None, "busy": False, "error": "", "auto": False,
                                   "locked_until": 0, "auth_until": 0}
        for cid in list(self.clients):
            if cid not in keep:
                del self.clients[cid]
                self.state.pop(cid, None)

    def has(self, cid):
        return cid in self.clients

    def info(self, cid):
        s = self.state.get(cid)
        if not s:
            return None
        return {"on": s["on"], "busy": s["busy"], "error": s["error"]}

    def _send(self, cid, on, why):
        if cid not in self.clients:
            return
        client = self.clients[cid][2]
        st = self.state[cid]
        st["busy"] = True

        def work():
            kind, wait = "", 0
            want = on
            try:
                if want is None:                 # زر 💡: عكس الحالة الفعلية
                    now_on = client.get() if hasattr(client, "get") else None
                    want = not (now_on if now_on is not None else bool(st["on"]))
                client.set(want)
                err = ""
            except LightError as e:
                err, kind, wait = str(e), e.kind, e.wait
            except Exception:
                err = "ما قدرت أتحكم بالنور"
            self.post(self._done, cid, client, want, why, err, kind, wait)
        self.spawn(work)

    def _done(self, cid, client, on, why, err, kind="", wait=0):
        st = self.state.get(cid)
        if not st or self.clients.get(cid, (None, None, None))[2] is not client:
            return                           # الإعدادات تغيرت أثناء الطلب
        st["busy"] = False
        if kind == "locked":                 # الكاميرا قفلت الدخول: ولا محاولة لين يخلص الوقت
            st["locked_until"] = self.clock() + (wait or 30 * 60)
        elif kind == "auth":                 # كلمة مرور غلط: ما نكرر تلقائياً (المحاولات تقفل الكاميرا)
            st["auth_until"] = self.clock() + AUTH_PAUSE
        if err:
            if st["error"] != err:           # نفس الخطأ ما يتكرر في السجل
                self.log.write("نور الكاميرا", "camera", "failed", err)
            st["error"] = err
        else:
            st["error"] = ""
            st["on"] = on
            st["locked_until"] = st["auth_until"] = 0
            if why == "door":
                self.log.write("نور الكاميرا", "camera", "info",
                               "اشتغل مع فتح الباب" if on else "طفى بعد قفل الباب")
        self.on_change()

    def toggle(self, cid):
        """زر 💡: يشغّل أو يطفي. التشغيل اليدوي ما يطفيه قفل الباب."""
        st = self.state.get(cid)
        if not st or st["busy"]:
            return False
        left = st["locked_until"] - self.clock()
        if left > 0:                         # مقفلة: ما نرسل، نقول له كم باقي
            st["error"] = ("الكاميرا وقفت الدخول مؤقتاً بعد محاولات كثيرة، جرّب بعد "
                           f"{max(1, -(-int(left) // 60))} دقيقة")
            self.on_change()
            return False
        st["auto"] = False
        self._send(cid, None, "manual")
        self.on_change()
        return True

    def door(self, is_open, night):
        """من الحساس: انفتح بالليل = شغّل الكل، انقفل = طفّ اللي شغلناه نحن مع الباب."""
        now = self.clock()
        for cid, st in self.state.items():
            if st["locked_until"] > now or st["auth_until"] > now:
                continue                     # ننتظر: ما نزيد المحاولات على الكاميرا
            if is_open and night and st["on"] is not True:
                st["auto"] = True
                self._send(cid, True, "door")
            elif not is_open and st["auto"]:
                st["auto"] = False
                self._send(cid, False, "door")
        self.on_change()


# ---------------- تشخيص النور (لكاميرا ما يشتغل فيها النور) ----------------
PRIVATE_KEYS = ("mac", "dev_id", "hw_id", "oem_id", "ip", "ssid", "sn", "serial", "token", "password",
                "longitude", "latitude", "cloud", "uid", "user")


def _clean(value):
    """القراءات بدون المعلومات الخاصة (رقم الجهاز، الشبكة...)."""
    if isinstance(value, dict):
        return {k: ("***" if any(p in str(k).lower() for p in PRIVATE_KEYS) else _clean(v))
                for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def diagnose(host, password, path, sleep=time.sleep, camera=None):
    """يقرأ إعدادات النور من الكاميرا ويجرب كل طريقة 8 ثواني (يسجل الوقت)، ويكتب ملف نصي.
    ما يغير إعدادات الكاميرا إلا مدة الكشاف، ويرجعها مثل ما كانت."""
    lines = [f"Hatch light check · {datetime.datetime.now():%Y-%m-%d %H:%M:%S}", ""]
    try:
        if camera is None:
            from pytapo import Tapo
            camera = Tapo(host, LIGHT_USER, password, password, printWarnInformation=False)
    except Exception as e:
        lines.append(f"login: ERROR {_detail(e, password)}")
        _write(path, lines)
        return False
    reads = [
        ("model", lambda: {k: v for k, v in (camera.getBasicInfo().get("device_info", {})
                                              .get("basic_info", {}) or {}).items()
                           if k in ("device_model", "sw_version", "hw_version", "device_type")}),
        ("night_vision_mode", camera.getNightVisionModeConfig),
        ("night_vision_capability", camera.getNightVisionCapability),
        ("whitelamp_config", camera.getWhitelampConfig),
        ("whitelamp_status", camera.getWhitelampStatus),
        ("whitelamp_capability", lambda: camera.executeFunction(
            "getWhitelampCapability", {"image_capability": {"name": "white_lamp"}})),
        ("force_whitelamp", camera.getForceWhitelampState),
        ("floodlight_capability", camera.getFloodlightCapability),
        ("floodlight_status", camera.getFloodlightStatus),
        ("alarm_config", camera.getAlarmConfig),
    ]
    import json
    for name, fn in reads:
        try:
            text = json.dumps(_clean(fn()), ensure_ascii=False)
        except Exception as e:
            text = "ERROR " + _detail(e, password)
        lines.append(f"{name}: {text[:1500]}")
    lines += ["", "Tests (watch the camera; each light test lasts 8 seconds):"]
    old_force_time = None
    try:
        cfg = camera.getWhitelampConfig()
        old_force_time = cfg.get("wtl_force_time") if isinstance(cfg, dict) else None
    except Exception:
        pass
    def reverse(on):
        status = _find(camera.getWhitelampStatus(), "status")
        if (str(status) not in ("0", "off", "None")) != on:
            camera.reverseWhitelampStatus()
    tests = [
        ("0 reverse white lamp", reverse, None),
        ("1 force white lamp", lambda on: camera.setForceWhitelampState(on), None),
        ("2 force white lamp + 60 s time", lambda on: camera.setForceWhitelampState(on),
         lambda: camera.setWhitelampConfig(forceTime=60)),
        ("3 floodlight", lambda on: camera.manualFloodlightOp(on), None),
    ]
    for name, fn, prepare in tests:
        stamp = f"{datetime.datetime.now():%H:%M:%S}"
        try:
            if prepare:
                prepare()
            fn(True)
            result = "sent"
        except Exception as e:
            result = "ERROR " + _detail(e, password)
        sleep(8)
        try:
            fn(False)
        except Exception:
            pass
        lines.append(f"{stamp}  test {name}: {result}")
        sleep(3)
    if old_force_time is not None:
        try:
            camera.setWhitelampConfig(forceTime=old_force_time)
        except Exception:
            pass
    _write(path, lines)
    return True


def _write(path, lines):
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
