"""كاميرا المراقبة: صورة ثابتة افتراضياً، وبث مباشر بس لما المستخدم يطلبه.

- رابط البث (RTSP) يُعرف من الكاميرا نفسها عبر ONVIF، أو يُكتب مباشرة (rtsp://...).
- الفك بـ PyAV (ffmpeg)، وكل صورة تتحول JPEG.
- الصفحة تعرض الصور من سيرفر صغير على 127.0.0.1 فقط، برابط فيه رمز عشوائي.
- البث يشتغل فقط وفيه صفحة تشاهده، ويوقف بعدها بثانيتين.
- اسم المستخدم وكلمة المرور ما يُكتبان في أي سجل أو رسالة (scrub)."""
import base64
import datetime
import hashlib
import http.server
import io
import itertools
import os
import re
import secrets
import socket
import socketserver
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

LIVE_FPS = 15                 # أقصى صور في الثانية للصفحة
MAX_WIDTH = {"sub": 960, "main": 1920}
IDLE_STOP = 2.0               # ثواني بدون مشاهد ثم يوقف البث
TIMEOUT = 8


class CameraError(Exception):
    def __init__(self, text, auth=False, refused=False, timeout=False):
        super().__init__(text)
        self.auth = auth           # الكاميرا تطلب اسم مستخدم وكلمة مرور (أو غلط)
        self.refused = refused     # الجهاز موجود بس المنفذ مقفل: نجرب منفذ ثاني
        self.timeout = timeout     # ما فيه رد أبداً (يمكن المنفذ محجوب، أو الجهاز مطفي)


# منافذ ONVIF المعروفة عند أغلب الكاميرات
ONVIF_PORTS = [2020, 80, 8000, 8080, 8899, 888, 5000]


# ---------- إخفاء بيانات الدخول ----------
def scrub(text, *secrets_):
    text = re.sub(r"(\w+://)[^/@\s]+@", r"\1***@", str(text))
    for s in secrets_:
        if s:
            for form in {s, urllib.parse.quote(s, safe="")}:
                text = text.replace(form, "***")
    return text


def with_login(url, user, password):
    """يضيف اسم المستخدم وكلمة المرور لرابط rtsp إذا ما فيه."""
    p = urllib.parse.urlsplit(url)
    if not user or "@" in p.netloc:
        return url
    q = lambda s: urllib.parse.quote(s or "", safe="")
    login = q(user) + (":" + q(password) if password else "")
    return urllib.parse.urlunsplit((p.scheme, f"{login}@{p.netloc}", p.path, p.query, p.fragment))


def same_host(url, host):
    """الكاميرا أحياناً ترجع عنوان داخلي غير اللي كتبه المستخدم: نستخدم عنوانه."""
    p = urllib.parse.urlsplit(url)
    if not p.hostname or p.hostname == host:
        return url
    netloc = host if p.port is None else f"{host}:{p.port}"
    if ":" in host and not host.startswith("["):
        netloc = f"[{host}]" + (f":{p.port}" if p.port else "")
    return urllib.parse.urlunsplit((p.scheme, netloc, p.path, p.query, p.fragment))


# ---------- ONVIF (بدون مكتبات خارجية) ----------
NS = {
    "s": "http://www.w3.org/2003/05/soap-envelope",
    "tds": "http://www.onvif.org/ver10/device/wsdl",
    "trt": "http://www.onvif.org/ver10/media/wsdl",
    "tt": "http://www.onvif.org/ver10/schema",
}
WSSE = ("http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd")
WSU = ("http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd")
DIGEST = ("http://docs.oasis-open.org/wss/2004/01/"
          "oasis-200401-wss-username-token-profile-1.0#PasswordDigest")


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _find_all(root, name):
    return [e for e in root.iter() if _local(e.tag) == name]


def _find(root, name):
    found = _find_all(root, name)
    return found[0] if found else None


class Onvif:
    def __init__(self, host, port, user, password, timeout=TIMEOUT):
        self.host, self.port = host, int(port or 80)
        self.user, self.password = user or "", password or ""
        self.timeout = timeout
        self.offset = 0.0          # فرق ساعة الكاميرا عن ساعة الجهاز
        self._http_auth = None     # opener بدخول HTTP (Digest/Basic) إذا طلبته الكاميرا

    def _open(self, req):
        if self._http_auth is not None:
            return self._http_auth.open(req, timeout=self.timeout)
        return urllib.request.urlopen(req, timeout=self.timeout)

    def _url(self):
        h = f"[{self.host}]" if ":" in self.host else self.host
        return f"http://{h}:{self.port}/onvif/device_service"

    def _security(self):
        if not self.user:
            return ""
        nonce = secrets.token_bytes(16)
        now = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=self.offset)
        created = now.strftime("%Y-%m-%dT%H:%M:%S.000Z")
        digest = base64.b64encode(hashlib.sha1(
            nonce + created.encode() + self.password.encode()).digest()).decode()
        esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        return (f'<s:Header><Security xmlns="{WSSE}" s:mustUnderstand="1"><UsernameToken>'
                f"<Username>{esc(self.user)}</Username>"
                f'<Password Type="{DIGEST}">{digest}</Password>'
                f'<Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/'
                f'oasis-200401-wss-soap-message-security-1.0#Base64Binary">'
                f"{base64.b64encode(nonce).decode()}</Nonce>"
                f'<Created xmlns="{WSU}">{created}</Created>'
                f"</UsernameToken></Security></s:Header>")

    def call(self, url, body, auth=True):
        env = (f'<?xml version="1.0" encoding="utf-8"?>'
               f'<s:Envelope xmlns:s="{NS["s"]}" xmlns:tds="{NS["tds"]}" '
               f'xmlns:trt="{NS["trt"]}" xmlns:tt="{NS["tt"]}">'
               f'{self._security() if auth else ""}<s:Body>{body}</s:Body></s:Envelope>')
        req = urllib.request.Request(url, data=env.encode(), method="POST", headers={
            "Content-Type": "application/soap+xml; charset=utf-8"})
        try:
            with self._open(req) as r:
                data = r.read()
        except urllib.error.HTTPError as e:
            data = e.read()
            challenge = (e.headers.get("WWW-Authenticate") or "").lower() if e.headers else ""
            if e.code == 401 and self.user and self._http_auth is None and \
                    ("digest" in challenge or "basic" in challenge):
                # بعض الكاميرات (Dahua وImou وغيرها) تطلب دخول HTTP بدل توقيع ONVIF، أو مع التوقيع
                mgr = urllib.request.HTTPPasswordMgrWithDefaultRealm()
                p = urllib.parse.urlsplit(url)
                mgr.add_password(None, f"{p.scheme}://{p.netloc}/", self.user, self.password)
                handler = (urllib.request.HTTPDigestAuthHandler if "digest" in challenge
                           else urllib.request.HTTPBasicAuthHandler)
                self._http_auth = urllib.request.build_opener(handler(mgr))
                return self.call(url, body, auth)
            fault = _fault(data)
            if fault or e.code in (400, 401, 403, 500):
                if _is_auth(fault, e.code):
                    raise CameraError(_auth_text(self.user), auth=True)
                raise CameraError(f"الكاميرا رفضت الطلب ({fault or e.code})")
            raise CameraError(f"الكاميرا ردت بخطأ {e.code}")
        except (urllib.error.URLError, OSError) as e:
            reason = getattr(e, "reason", e)
            where = f"{self.host}:{self.port}"
            if isinstance(reason, ConnectionRefusedError):
                raise CameraError(f"الكاميرا رفضت الاتصال على المنفذ {self.port}", refused=True)
            if isinstance(reason, (TimeoutError, socket.timeout)):
                raise CameraError(f"ما فيه رد من {where}. تأكد إن الـ IP صحيح وإن الكاميرا شغالة",
                                  timeout=True)
            raise CameraError(f"ما قدرت أوصل للكاميرا على {where} ({reason})")
        try:
            root = ET.fromstring(data)
        except ET.ParseError:
            raise CameraError("رد الكاميرا مو ONVIF")
        fault = _find(root, "Fault")
        if fault is not None:
            text = _fault(data)
            if _is_auth(text, 0):
                raise CameraError(_auth_text(self.user), auth=True)
            raise CameraError(f"الكاميرا رفضت الطلب ({text})")
        return root

    def sync_clock(self, url):
        """ساعة الكاميرا (بدون دخول، حسب المعيار) عشان التوقيع ما ينرفض."""
        try:
            root = self.call(url, "<tds:GetSystemDateAndTime/>", auth=False)
        except CameraError:
            return
        utc = _find(root, "UTCDateTime")
        if utc is None:
            return
        try:
            d, t = _find(utc, "Date"), _find(utc, "Time")
            cam = datetime.datetime(
                int(_find(d, "Year").text), int(_find(d, "Month").text), int(_find(d, "Day").text),
                int(_find(t, "Hour").text), int(_find(t, "Minute").text),
                int(_find(t, "Second").text), tzinfo=datetime.timezone.utc)
        except (AttributeError, TypeError, ValueError):
            return
        self.offset = (cam - datetime.datetime.now(datetime.timezone.utc)).total_seconds()

    def stream_uri(self, quality="sub"):
        device = self._url()
        self.sync_clock(device)
        root = self.call(device, "<tds:GetCapabilities><tds:Category>Media</tds:Category>"
                                 "</tds:GetCapabilities>")
        media = None
        for m in _find_all(root, "Media"):
            x = _find(m, "XAddr")
            if x is not None and x.text:
                media = same_host(x.text.strip(), self.host)
                break
        if not media:
            raise CameraError("الكاميرا ما تدعم بث ONVIF (Media)")
        root = self.call(media, "<trt:GetProfiles/>")
        profiles = []
        for p in _find_all(root, "Profiles"):
            token = p.get("token")
            res = _find(p, "Resolution")
            w = h = 0
            if res is not None:
                try:
                    w, h = int(_find(res, "Width").text), int(_find(res, "Height").text)
                except (AttributeError, TypeError, ValueError):
                    pass
            if token:
                profiles.append((token, w, h))
        if not profiles:
            raise CameraError("ما لقيت أي بث في الكاميرا")
        token = pick_profile(profiles, quality)[0]
        root = self.call(media, (
            "<trt:GetStreamUri><trt:StreamSetup><tt:Stream>RTP-Unicast</tt:Stream>"
            "<tt:Transport><tt:Protocol>RTSP</tt:Protocol></tt:Transport></trt:StreamSetup>"
            f"<trt:ProfileToken>{token}</trt:ProfileToken></trt:GetStreamUri>"))
        uri = _find(root, "Uri")
        if uri is None or not (uri.text or "").strip():
            raise CameraError("الكاميرا ما أعطت رابط البث")
        return same_host(uri.text.strip(), self.host)


def pick_profile(profiles, quality):
    """خفيفة: أصغر بث عرضه 640 أو أكثر (البث الثانوي عادة). عالية: الأكبر."""
    by_size = sorted(profiles, key=lambda p: p[1] * p[2])
    if quality == "main":
        return by_size[-1]
    for p in by_size:
        if p[1] >= 640:
            return p
    return by_size[-1]


def _fault(data):
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return ""
    parts = [(e.text or "").strip() for e in root.iter()
             if _local(e.tag) in ("Value", "Text") and (e.text or "").strip()]
    return " / ".join(parts)[:200]


def _is_auth(text, code):
    return code in (401, 403) or bool(re.search(r"NotAuthorized|Unauthorized|Sender", text or ""))


def _auth_text(user):
    return ("اسم المستخدم أو كلمة مرور الكاميرا غلط" if user
            else "الكاميرا تطلب اسم المستخدم وكلمة المرور")


# ---------- قراءة الصور ----------
class StreamStats:
    """سرعة البث: كم إطار يجي من الكاميرا، وكم نحوّل، وكم نتأخر عنها.
    behind: كم صار البرنامج متأخر عن الكاميرا من أول البث (لو يكبر = الجهاز ما يلحق)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        with self.lock:
            self.t = time.monotonic()
            self.decoded = self.converted = 0
            self.conv_time = 0.0
            self.first = None            # (وقت، pts) أول إطار
            self.best = None             # أقل فرق شفناه
            self.behind = 0.0
            self.rates = None

    def frame(self, pts):
        now = time.monotonic()
        with self.lock:
            self.decoded += 1
            if pts is not None:
                if self.first is None:
                    self.first = (now, pts)
                lag = (now - self.first[0]) - (pts - self.first[1])
                self.best = lag if self.best is None else min(self.best, lag)
                self.behind = lag - self.best
            self._roll(now)

    def converted_one(self, seconds):
        with self.lock:
            self.converted += 1
            self.conv_time += seconds

    def _roll(self, now):
        span = now - self.t
        if span >= 2.0:
            self.rates = (self.decoded / span, self.converted / span,
                          1000 * self.conv_time / max(self.converted, 1), self.behind)
            self.t, self.decoded, self.converted, self.conv_time = now, 0, 0, 0.0


def stream_error(url, e):
    """رسالة واضحة لما البث ما ينفتح، بدل نص الخطأ الخام (وبدون اسم المستخدم وكلمة المرور)."""
    from urllib.parse import urlsplit
    try:
        u = urlsplit(url)
        where = f"{u.hostname}:{u.port}" if u.port else (u.hostname or "")
    except ValueError:
        where = ""
    text = str(e)
    code = getattr(e, "errno", None)
    codes = {abs(code)} if isinstance(code, int) else set()
    codes |= {int(n) for n in re.findall(r"(?:Errno|number)\s*-?(\d+)", text)}
    low = text.lower()
    if codes & {138, 110, 10060} or "timed out" in low or "timeout" in low:
        return f"الكاميرا ما ردت على {where}. تأكد إنها شغالة ومتصلة بنفس الشبكة وإن الـ IP ما تغيّر"
    if codes & {107, 111, 10061} or "refused" in low:
        return f"الكاميرا رفضت الاتصال على {where}. تأكد إن خاصية RTSP مفعّلة في إعدادات الكاميرا"
    if codes & {113, 118, 10051, 10065} or "unreachable" in low:
        return f"ما فيه طريق للكاميرا {where}. تأكد إن الجهاز والكاميرا على نفس الشبكة"
    if "404" in text or "not found" in low:
        return f"الكاميرا ما فيها هالبث على {where}. جرّب البحث التلقائي عن الكاميرا من جديد"
    return f"ما انفتح البث: {text.replace(url, '').strip(' :\'\"') or type(e).__name__}"


def av_frames(url, max_width, fps=None, stats=None, sink=None):
    """يرجع صور JPEG من البث واحدة واحدة. يرفع CameraError إذا ما فتح.
    fps: أقصى صور في الثانية. نفك كل الإطارات (لازم للفيديو) بس نحوّل لصورة اللي نعرضها
    فقط، وإلا الجهاز يتأخر عن الكاميرا والتأخير يكبر مع الوقت."""
    import av
    from PIL import Image, JpegImagePlugin  # noqa: F401  PyAV يحتاجها، وكذا PyInstaller يضمها
    opts = {"rtsp_transport": "tcp", "timeout": "5000000"} if url.startswith("rtsp") else {}
    try:
        container = av.open(url, options=opts, timeout=(TIMEOUT, TIMEOUT))
    except Exception as e:
        auth = bool(re.search(r"401|Unauthorized|403|Forbidden", str(e)))
        raise CameraError("الكاميرا تطلب اسم المستخدم وكلمة المرور" if auth
                          else stream_error(url, e), auth=auth)
    try:
        if not container.streams.video:
            raise CameraError("البث ما فيه فيديو")
        stream = container.streams.video[0]
        ctx = stream.codec_context
        ctx.thread_type = "AUTO"
        ctx.thread_count = 2      # كل خيط فك له إطارات في الذاكرة: خيطين يكفون
        gap = 1.0 / fps if fps else 0.0
        due = 0.0
        for frame in _decoded(container, stream, sink):
            if stats is not None:
                try:
                    stats.frame(float(frame.pts * stream.time_base) if frame.pts is not None else None)
                except Exception:
                    pass
            if gap:
                now = time.monotonic()
                if now < due:
                    continue                       # انفك (لازم) بس ما نحوّله: الأحدث أهم
                due = max(due + gap, now - gap / 2)   # معدل ثابت مهما كانت سرعة الكاميرا
            w, h = frame.width, frame.height
            if w > max_width:
                w, h = max_width, round(h * max_width / w / 2) * 2
            t0 = time.monotonic()
            buf = io.BytesIO()
            frame.to_image(width=w, height=h).save(buf, "JPEG", quality=80)
            if stats is not None:
                stats.converted_one(time.monotonic() - t0)
            yield buf.getvalue()
    except CameraError:
        raise
    except Exception as e:
        raise CameraError(f"انقطع البث: {e}")
    finally:
        container.close()


# ---------- التسجيل ----------
class Recorder:
    """يحفظ البث نفسه في MP4 بدون إعادة ترميز (نسخ الحزم كما جت من الكاميرا).

    feed() من خيط البث لكل حزمة فيديو؛ start()/stop() من أي خيط.
    الملف يبدأ من أول إطار مفتاحي عشان يشتغل من أوله."""

    def __init__(self):
        self._lock = threading.Lock()
        self.path = None
        self.started_at = None
        self.error = ""
        self._want = False
        self._out = None
        self._ost = None
        self._t0 = None
        self._last_dts = None
        self.packets = 0

    @property
    def active(self):
        return self._want

    def start(self, path, now=None):
        with self._lock:
            if self._want:
                return False
            self.path, self.error, self.packets = path, "", 0
            self.started_at = now if now is not None else time.time()
            self._want = True
            self._out = self._ost = self._t0 = self._last_dts = None
            return True

    def feed(self, packet, in_stream):
        with self._lock:
            if not self._want or packet.dts is None or packet.size == 0:
                return
            try:
                if self._out is None:
                    if not packet.is_keyframe:
                        return
                    import av
                    os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
                    self._out = av.open(self.path, "w", format="mp4")
                    self._ost = self._out.add_stream_from_template(in_stream)
                    self._t0 = packet.dts
                dts = packet.dts - self._t0
                if self._last_dts is not None and dts <= self._last_dts:
                    return                           # حزمة مكررة أو رجعت للوراء: نتخطاها
                self._last_dts = dts
                if packet.pts is not None:
                    packet.pts = max(packet.pts - self._t0, dts)
                packet.dts = dts
                packet.stream = self._ost
                self._out.mux(packet)
                self.packets += 1
            except Exception as e:
                self.error = f"توقف التسجيل: {e}"
                self._close()
                self._want = False

    def _close(self):
        out, self._out = self._out, None
        if out is not None:
            try:
                out.close()
            except Exception as e:
                self.error = self.error or f"ما انحفظ الملف كامل: {e}"

    def stop(self):
        """يقفل الملف. يرجع (المسار أو None، رسالة خطأ)."""
        with self._lock:
            was = self._want or self._out is not None
            self._want = False
            had = self._out is not None
            self._close()
            if not was:
                return None, ""
            if not had and not self.error:
                return None, "ما وصلت صورة من الكاميرا أثناء التسجيل"
            return (self.path if had else None), self.error


def _decoded(container, stream, sink):
    """الإطارات من الحزم؛ وكل حزمة تروح للتسجيل (sink) بعد ما تنفك."""
    for packet in container.demux(stream):
        frames = packet.decode()
        if sink is not None:
            try:
                sink(packet, stream)
            except Exception:
                pass
        yield from frames


# ---------- الخدمة ----------
class CameraService:
    """on_change(): تتغير الحالة أو تجي صورة جديدة (من أي خيط).
    resolver(config) -> رابط البث، frames(url, max_width) -> صور JPEG. للاختبار."""

    def __init__(self, on_change=lambda: None, resolver=None, frames=av_frames, clock=time.time):
        self.on_change = on_change
        self.resolver = resolver or resolve
        self.frames = frames
        self.stats = StreamStats()
        self.clock = clock
        self.config = None
        self.state, self.error = "off", ""
        self.still, self.still_at, self.still_no = None, None, 0
        self.live = False
        self.token = secrets.token_urlsafe(24)
        self.server = None
        self._url = None               # رابط البث بعد ONVIF (فيه بيانات الدخول)
        self._gen = 0                  # يزيد مع كل تغيير إعدادات: الخيوط القديمة توقف
        self._lock = threading.Lock()
        self._frame = threading.Condition(self._lock)
        self._latest, self._latest_no = None, 0
        self._viewers = 0
        self._live_thread = None
        self._grabbing = False
        self.found_port = None         # منفذ ONVIF الصحيح إذا غير اللي في الإعدادات
        self.recorder = Recorder()
        self._rec_viewer = False
        self.on_saved = lambda path, error: None   # التسجيل انقفل (بالأمر أو لأن البث وقف)

    # ---------- الإعدادات ----------
    def configure(self, config):
        """config: {"host", "port", "user", "password", "quality"} أو None = مطفية."""
        with self._lock:
            if config == self.config:
                return False
            self.config = config
            self._gen += 1
            self._url = None
            self.live = False
            self.still, self.still_at = None, None
            self.state, self.error = ("idle" if config else "off"), ""
            self._frame.notify_all()
        if config:
            self._start_server()
        self.on_change()
        return True

    def _secrets(self):
        c = self.config or {}
        return (c.get("password"), c.get("user"))

    def _start_server(self):
        if self.server:
            return
        service = self

        class Handler(MjpegHandler):
            cam = service
        self.server = LocalServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True, name="camera-http").start()

    def base(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}" if self.server else None

    def info(self):
        """للواجهة. الروابط محلية وفيها الرمز فقط، بدون بيانات الكاميرا."""
        if not self.config:
            return None
        base = self.base()
        return {
            "state": self.state,
            "error": self.error,
            "live": self.live,
            "still": f"{base}/still/{self.token}/{self.still_no}.jpg" if self.still else None,
            "still_at": self.still_at,
            "live_url": f"{base}/live/{self.token}/{self.still_no}" if self.live else None,
            "rec": self.recorder.started_at if self.recorder.active else None,
        }

    def _set(self, gen, state, error=""):
        with self._lock:
            if gen != self._gen:
                return
            self.state, self.error = state, error
        self.on_change()

    def _resolve(self, gen):
        if self._url:
            return self._url
        url = self.resolver(self.config)
        if isinstance(url, tuple):             # لقى ONVIF على منفذ ثاني
            url, port = url
            with self._lock:
                if gen == self._gen:
                    self.found_port = port
        with self._lock:
            if gen == self._gen:
                self._url = url
        return url

    # ---------- صورة ثابتة ----------
    def grab_still(self):
        """صورة وحدة من البث في الخلفية. ما يسوي شي إذا البث المباشر شغال."""
        with self._lock:
            if not self.config or self._grabbing or self.live:
                return False
            self._grabbing = True
            gen = self._gen
            if self.state != "live":
                self.state, self.error = "loading", ""
        self.on_change()
        threading.Thread(target=self._grab, args=(gen,), daemon=True, name="camera-still").start()
        return True

    def _grab(self, gen):
        try:
            url = self._resolve(gen)
            frames = self.frames(url, MAX_WIDTH.get(self.config.get("quality"), 960))
            try:
                jpeg = next(iter(frames))
            except StopIteration:
                raise CameraError("البث ما أرسل أي صورة")
            finally:
                close = getattr(frames, "close", None)
                if close:
                    close()
            self._store_still(gen, jpeg)
            self._set(gen, "still")
        except CameraError as e:
            self._fail(gen, e)
        except Exception as e:               # أي خطأ غير متوقع ما يوقف البرنامج
            self._fail(gen, CameraError(f"خطأ في الكاميرا: {e}"))
        finally:
            with self._lock:
                self._grabbing = False

    def _fail(self, gen, error):
        with self._lock:
            if gen == self._gen:
                self._url = None             # يمكن تغير عنوان البث: نسأل ONVIF من جديد
        self._set(gen, "auth" if getattr(error, "auth", False) else "error",
                  scrub(error, *self._secrets()))

    def _store_still(self, gen, jpeg):
        with self._lock:
            if gen != self._gen:
                return
            self.still, self.still_at = jpeg, self.clock()
            self.still_no += 1

    # ---------- لقطة للسجل ----------
    def snapshot_to(self, path, done=lambda path, ok: None, width=640):
        """لقطة وحدة تنحفظ في path (للسجل). من البث إذا شغال، وإلا صورة جديدة من الكاميرا.
        ما تغيّر حالة الكاميرا في الواجهة. done(path, ok) من خيط ثاني."""
        with self._lock:
            if not self.config or self.state == "auth":
                return False
            gen = self._gen
            latest = self._latest if self.live else None
        threading.Thread(target=self._snapshot, args=(gen, path, latest, width, done),
                         daemon=True, name="camera-snap").start()
        return True

    def _snapshot(self, gen, path, jpeg, width, done):
        ok = False
        try:
            if jpeg is None:
                frames = self.frames(self._resolve(gen), width)
                try:
                    jpeg = next(iter(frames))
                finally:
                    close = getattr(frames, "close", None)
                    if close:
                        close()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(jpeg)
            os.replace(tmp, path)
            ok = True
        except Exception:
            pass                             # بدون لقطة: السجل يبين العملية بدون صورة
        try:
            done(path, ok)
        except Exception:
            pass

    # ---------- بث مباشر ----------
    def set_live(self, on):
        with self._lock:
            if not self.config or self.live == bool(on):
                return False
            self.live = bool(on)
            if self.live:
                self.state, self.error = "connecting", ""
            else:
                self._frame.notify_all()
                if self.state in ("connecting", "live"):
                    self.state = "still" if self.still else "idle"
        self.on_change()
        return True

    # ---------- التسجيل ----------
    @property
    def recording(self):
        return self.recorder.active

    def start_recording(self, path):
        """يبدأ التسجيل (ويشغّل البث لو كان واقف). البث يبقى شغال لين يوقف التسجيل."""
        if not self.config or self.recorder.active or self.frames is not av_frames and \
                not getattr(self.frames, "records", False):
            return False
        if not self.recorder.start(path, self.clock()):
            return False
        self.set_live(True)
        with self._lock:
            add = not self._rec_viewer
            self._rec_viewer = True
        if add:
            self._viewer(+1)
        self.on_change()
        return True

    def stop_recording(self):
        """يوقف ويحفظ. يرجع (المسار أو None، رسالة خطأ)."""
        path, error = self.recorder.stop()
        self._drop_rec_viewer()
        self.on_change()
        return path, error

    def _drop_rec_viewer(self):
        with self._lock:
            had, self._rec_viewer = self._rec_viewer, False
        if had:
            self._viewer(-1)

    def _viewer(self, delta):
        with self._lock:
            self._viewers += delta
            start = (delta > 0 and self.live and
                     (self._live_thread is None or not self._live_thread.is_alive()))
            if start:
                gen = self._gen
                self._live_thread = threading.Thread(
                    target=self._run_live, args=(gen,), daemon=True, name="camera-live")
                self._live_thread.start()

    def _keep_live(self, gen):
        with self._lock:
            return gen == self._gen and self.live and \
                (self._viewers > 0 or self.clock() - self._idle_since < IDLE_STOP)

    def _run_live(self, gen):
        self._idle_since = self.clock()
        frames = None
        last, last_jpeg = 0.0, None
        # لو فيه صورة ثابتة قيد الجلب ننتظرها: بعض الكاميرات تقبل اتصال واحد بس
        end = time.monotonic() + TIMEOUT + 2
        while self._grabbing and gen == self._gen and time.monotonic() < end:
            time.sleep(0.05)
        try:
            url = self._resolve(gen)
            width = MAX_WIDTH.get(self.config.get("quality"), 960)
            frames = self._open_frames(url, width)
            it = iter(frames)
            try:
                head = [next(it)]
            except StopIteration:
                head = []
            except CameraError as e:
                # فتح البث فشل (الكاميرا مشغولة لحظة بعد الصورة الثابتة مثلاً): محاولة وحدة بعد شوي
                if e.auth or gen != self._gen:
                    raise
                if hasattr(frames, "close"):
                    frames.close()
                time.sleep(1.5)
                if gen != self._gen or not self.live:
                    raise
                frames = self._open_frames(url, width)
                it = iter(frames)
                head = [next(it, None)]
                head = [h for h in head if h is not None]
            first = True
            for jpeg in itertools.chain(head, it):
                with self._lock:
                    if self._viewers > 0:
                        self._idle_since = self.clock()
                if not self._keep_live(gen):
                    break
                now = time.monotonic()
                if now - last < 0.5 / LIVE_FPS:         # av_frames يحدّد السرعة؛ هذا للمصادر الثانية
                    continue
                last, last_jpeg = now, jpeg
                with self._lock:
                    self._latest = jpeg
                    self._latest_no += 1
                    self._frame.notify_all()
                if first:
                    first = False
                    self._set(gen, "live")
        except CameraError as e:
            with self._lock:
                if gen == self._gen:
                    self.live = False
                    self._frame.notify_all()
            self._fail(gen, e)
            return
        except Exception as e:
            with self._lock:
                if gen == self._gen:
                    self.live = False
            self._fail(gen, CameraError(f"خطأ في الكاميرا: {e}"))
            return
        finally:
            if frames is not None and hasattr(frames, "close"):
                frames.close()
            if self.recorder.active:              # البث وقف والتسجيل شغال: نحفظ اللي انسجل
                path, error = self.recorder.stop()
                self._drop_rec_viewer()
                try:
                    self.on_saved(path, error or "انقطع البث أثناء التسجيل")
                except Exception:
                    pass
        # آخر صورة من البث تصير هي الصورة الثابتة
        if last_jpeg:
            self._store_still(gen, last_jpeg)
        with self._lock:
            if gen == self._gen:
                ended = self.live and self._viewers > 0
                if not self.live or self._viewers == 0:
                    self.state = "still" if self.still else "idle"
                if ended:                   # البث خلص من الكاميرا نفسها
                    self.live = False
                    self.state = "error"
                    self.error = "انقطع البث من الكاميرا"
                self._frame.notify_all()
        self.on_change()

    def _open_frames(self, url, width):
        if self.frames is av_frames:
            self.stats.reset()
            return av_frames(url, width, fps=LIVE_FPS, stats=self.stats, sink=self.recorder.feed)
        if getattr(self.frames, "records", False):      # للاختبار
            return self.frames(url, width, sink=self.recorder.feed)
        return self.frames(url, width)

    def wait_frame(self, after, timeout=1.0):
        """للسيرفر: أحدث صورة رقمها أكبر من after، أو None."""
        with self._frame:
            if self._latest_no <= after:
                self._frame.wait(timeout)
            if self._latest_no > after and self._latest:
                return self._latest_no, self._latest
            return None

    def close(self):
        with self._lock:
            self._gen += 1
            self.live = False
            self._frame.notify_all()
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None


def resolve(config):
    """رابط البث: مكتوب (rtsp://) أو من ONVIF."""
    host = (config.get("host") or "").strip()
    user, password = config.get("user") or "", config.get("password") or ""
    if re.match(r"^(rtsp|rtsps|http|https)://", host, re.I):
        return with_login(host, user, password)
    first = int(config.get("port") or 80)
    ports = [first] + [p for p in ONVIF_PORTS if p != first]
    first_error = None
    for i, port in enumerate(ports):
        try:
            # المنافذ الثانية بمهلة قصيرة: بعض الكاميرات تتجاهل المنفذ الغلط بدل ما ترفضه
            uri = Onvif(host, port, user, password, timeout=TIMEOUT if i == 0 else 3).stream_uri(
                config.get("quality") or "sub")
        except CameraError as e:
            if not (e.refused or e.timeout):
                raise                          # الجهاز رد على هالمنفذ: الخطأ منه، ما نكمل
            first_error = first_error or e
            continue
        url = with_login(uri, user, password)
        return url if port == first else (url, port)
    if first_error and first_error.timeout:
        raise first_error
    raise CameraError(f"الكاميرا رفضت الاتصال على كل منافذ ONVIF ({', '.join(map(str, ports))}). "
                      "تأكد إن الـ IP صحيح وإن ONVIF مفعّل في الكاميرا")


# ---------- السيرفر المحلي ----------
class LocalServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = False


class MjpegHandler(http.server.BaseHTTPRequestHandler):
    cam = None
    BOUNDARY = "hatchframe"

    def log_message(self, *args):        # بدون سجل (الرابط فيه الرمز)
        pass

    def do_GET(self):
        parts = self.path.split("?", 1)[0].strip("/").split("/")
        if len(parts) < 2 or not secrets.compare_digest(parts[1], self.cam.token):
            return self._send(404, b"")
        if parts[0] == "still":
            data = self.cam.still
            return self._send(200, data, "image/jpeg") if data else self._send(404, b"")
        if parts[0] == "live":
            return self._live()
        self._send(404, b"")

    def _send(self, code, body, ctype="text/plain"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _live(self):
        cam = self.cam
        if not cam.live:
            return self._send(404, b"")
        self.send_response(200)
        self.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={self.BOUNDARY}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        cam._viewer(+1)
        seen = cam._latest_no
        try:
            while cam.live:
                got = cam.wait_frame(seen)
                if not got:
                    continue
                seen, jpeg = got
                self.wfile.write(
                    f"--{self.BOUNDARY}\r\nContent-Type: image/jpeg\r\n"
                    f"Content-Length: {len(jpeg)}\r\n\r\n".encode() + jpeg + b"\r\n")
                self.wfile.flush()
        except OSError:
            pass                          # الصفحة قفلت الاتصال
        finally:
            cam._viewer(-1)
