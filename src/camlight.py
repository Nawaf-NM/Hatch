"""نور الكاميرا (الكشاف): يشتغل لما ينفتح الباب بالليل ويطفي لما ينقفل، وزر 💡 على الكاميرا.

الاتصال بالكاميرا على شبكة البيت مباشرة (بدون سحابة وبدون فتح أي منفذ)، وكل طلب في خيط
خاص عشان ما يعلق البرنامج. أي خطأ هنا ما يأثر على الباب أبداً: النور شي إضافي.
الأمر نفسه «شغّل» أو «طفّ» (مو «اعكس»)، فإرساله مرتين ما يغير شي.
"""
import datetime
import math
import queue
import threading

LIGHT_USER = "admin"              # حساب التحكم في الكاميرا مع كلمة مرور حساب التطبيق


class LightError(Exception):
    pass


class SpotLight:
    """التحكم بالكشاف عن طريق مكتبة pytapo (تنحمّل أول ما نحتاجها).
    الكاميرات تختلف: بعضها «كشاف أبيض» وبعضها «كشاف إضاءة»، فنجرب الطريقتين ونتذكر اللي اشتغلت."""

    WAYS = ("whitelamp", "floodlight")

    def __init__(self, host, password):
        self.host, self.password, self._cam, self.way = host, password, None, None

    def _camera(self):
        if self._cam is None:
            from pytapo import Tapo
            self._cam = Tapo(self.host, LIGHT_USER, self.password, self.password,
                             printWarnInformation=False)
        return self._cam

    def _do(self, way, on):
        cam = self._camera()
        if way == "whitelamp":
            cam.setForceWhitelampState(bool(on))
        else:
            cam.manualFloodlightOp(bool(on))

    def set(self, on):
        ways = (self.way,) if self.way else self.WAYS
        first = None
        for way in ways:
            try:
                self._do(way, on)
                self.way = way
                return
            except Exception as e:
                first = first or e
                if not _unsupported(e):          # كلمة مرور أو اتصال: الطريقة الثانية ما بتفرق
                    break
        self._cam = None                         # المرة الجاية نتصل من جديد
        if self.way and _unsupported(first):
            self.way = None
        raise LightError(_reason(first, self.password))


def _unsupported(e):
    text = str(e)
    low = text.lower()
    return any(k in text for k in ("-40106", "-40210", "-40209", "-40105")) or \
        "not supported" in low or "keyerror" in low or isinstance(e, (KeyError, AttributeError))


def _detail(e, password=""):
    """نص الخطأ الأصلي مختصر (للسجل، عشان نعرف السبب)، بدون كلمة المرور."""
    text = " ".join(str(e).split())
    if password:
        text = text.replace(password, "***")
    return f"{type(e).__name__}: {text}"[:160]


def _reason(e, password=""):
    text = str(e)
    low = text.lower()
    if "invalid authentication" in low or "-40401" in text or "password" in low or "auth" in low:
        return "كلمة مرور حساب التطبيق غلط، أو الكاميرا تحتاج تفعيل «التوافق مع الأطراف الثالثة»"
    if "timed out" in low or "timeout" in low or "unreachable" in low or "refused" in low \
            or "max retries" in low:
        return "الكاميرا ما ردت"
    if "suspension" in low or "-40404" in text:
        return "الكاميرا وقفت الدخول مؤقتاً بعد محاولات كثيرة، جرّب بعد شوي"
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

    def __init__(self, post, log, factory=None, spawn=None):
        self.post, self.log = post, log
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
                self.state[cid] = {"on": None, "busy": False, "error": "", "auto": False}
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
            try:
                client.set(on)
                err = ""
            except LightError as e:
                err = str(e)
            except Exception:
                err = "ما قدرت أتحكم بالنور"
            self.post(self._done, cid, client, on, why, err)
        self.spawn(work)

    def _done(self, cid, client, on, why, err):
        st = self.state.get(cid)
        if not st or self.clients.get(cid, (None, None, None))[2] is not client:
            return                           # الإعدادات تغيرت أثناء الطلب
        st["busy"] = False
        if err:
            if st["error"] != err:           # نفس الخطأ ما يتكرر في السجل
                self.log.write("نور الكاميرا", "camera", "failed", err)
            st["error"] = err
        else:
            st["error"] = ""
            st["on"] = on
            if why == "door":
                self.log.write("نور الكاميرا", "camera", "info",
                               "اشتغل مع فتح الباب" if on else "طفى بعد قفل الباب")
        self.on_change()

    def toggle(self, cid):
        """زر 💡: يشغّل أو يطفي. التشغيل اليدوي ما يطفيه قفل الباب."""
        st = self.state.get(cid)
        if not st or st["busy"]:
            return False
        on = not st["on"]
        st["auto"] = False
        self._send(cid, on, "manual")
        self.on_change()
        return True

    def door(self, is_open, night):
        """من الحساس: انفتح بالليل = شغّل الكل، انقفل = طفّ اللي شغلناه نحن مع الباب."""
        for cid, st in self.state.items():
            if is_open and night and st["on"] is not True:
                st["auto"] = True
                self._send(cid, True, "door")
            elif not is_open and st["auto"]:
                st["auto"] = False
                self._send(cid, False, "door")
        self.on_change()
