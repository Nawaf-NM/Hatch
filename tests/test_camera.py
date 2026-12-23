"""كاميرا وهمية: سيرفر ONVIF محلي + مصدر صور وهمي. لا اتصال بأي كاميرا حقيقية."""
import base64
import hashlib
import http.server
import io
import os
import re
import threading
import time
import urllib.error
import urllib.request

import pytest

import camera
from camera import CameraError, CameraService, Onvif, pick_profile, scrub, with_login


def jpeg(color=(200, 30, 30), size=(64, 36)):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


def wait(cond, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


# ---------- ONVIF وهمي ----------
class FakeOnvif(http.server.BaseHTTPRequestHandler):
    user, password = "admin", "p@ss:w/rd"
    seen = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        FakeOnvif.seen.append(body)
        port = self.server.server_address[1]
        if "GetSystemDateAndTime" in body:
            return self._ok("<tds:GetSystemDateAndTimeResponse><tds:SystemDateAndTime><tt:UTCDateTime>"
                            "<tt:Time><tt:Hour>1</tt:Hour><tt:Minute>2</tt:Minute><tt:Second>3</tt:Second></tt:Time>"
                            "<tt:Date><tt:Year>2026</tt:Year><tt:Month>1</tt:Month><tt:Day>2</tt:Day></tt:Date>"
                            "</tt:UTCDateTime></tds:SystemDateAndTime></tds:GetSystemDateAndTimeResponse>")
        if not self._authorized(body):
            return self._fault()
        if "GetCapabilities" in body:
            # عنوان داخلي مختلف: البرنامج لازم يستخدم العنوان اللي كتبه المستخدم
            return self._ok(f"<tds:GetCapabilitiesResponse><tds:Capabilities><tt:Media>"
                            f"<tt:XAddr>http://10.9.9.9:{port}/onvif/Media</tt:XAddr></tt:Media>"
                            f"</tds:Capabilities></tds:GetCapabilitiesResponse>")
        if "GetProfiles" in body:
            prof = lambda tok, w, h: (
                f'<trt:Profiles token="{tok}"><tt:VideoEncoderConfiguration><tt:Resolution>'
                f"<tt:Width>{w}</tt:Width><tt:Height>{h}</tt:Height></tt:Resolution>"
                f"</tt:VideoEncoderConfiguration></trt:Profiles>")
            return self._ok("<trt:GetProfilesResponse>" + prof("main", 2560, 1440) +
                            prof("sub", 640, 360) + prof("tiny", 320, 180) + "</trt:GetProfilesResponse>")
        if "GetStreamUri" in body:
            tok = re.search(r"<trt:ProfileToken>(\w+)<", body).group(1)
            return self._ok(f"<trt:GetStreamUriResponse><trt:MediaUri><tt:Uri>"
                            f"rtsp://10.9.9.9:554/{tok}</tt:Uri></trt:MediaUri></trt:GetStreamUriResponse>")
        self._fault()

    def _authorized(self, body):
        m = re.search(r"<Username>(.*?)</Username>.*?<Password[^>]*>(.*?)</Password>.*?"
                      r"<Nonce[^>]*>(.*?)</Nonce>.*?<Created[^>]*>(.*?)</Created>", body, re.S)
        if not m:
            return False
        user, digest, nonce, created = m.groups()
        want = base64.b64encode(hashlib.sha1(
            base64.b64decode(nonce) + created.encode() + FakeOnvif.password.encode()).digest()).decode()
        # الساعة: لازم يستخدم ساعة الكاميرا (2026-01-02)
        return user == FakeOnvif.user.replace("&", "&amp;") and digest == want and \
            created.startswith("2026-01-02T01:0")

    def _ok(self, inner):
        data = (f'<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
                f'xmlns:tds="http://www.onvif.org/ver10/device/wsdl" '
                f'xmlns:trt="http://www.onvif.org/ver10/media/wsdl" '
                f'xmlns:tt="http://www.onvif.org/ver10/schema"><s:Body>{inner}</s:Body></s:Envelope>').encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _fault(self):
        data = (b'<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body><s:Fault>'
                b"<s:Code><s:Value>s:Sender</s:Value><s:Subcode><s:Value>ter:NotAuthorized</s:Value>"
                b"</s:Subcode></s:Code><s:Reason><s:Text>Sender not Authorized</s:Text></s:Reason>"
                b"</s:Fault></s:Body></s:Envelope>")
        self.send_response(400)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def onvif_port():
    srv = http.server.HTTPServer(("127.0.0.1", 0), FakeOnvif)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    FakeOnvif.seen = []
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def test_onvif_finds_stream_with_camera_clock(onvif_port):
    o = Onvif("127.0.0.1", onvif_port, "admin", "p@ss:w/rd")
    assert o.stream_uri("sub") == "rtsp://127.0.0.1:554/sub"
    assert o.stream_uri("main") == "rtsp://127.0.0.1:554/main"
    assert all("p@ss" not in b for b in FakeOnvif.seen)      # كلمة المرور ما تنرسل كنص


def test_onvif_wrong_password_asks_for_login(onvif_port):
    with pytest.raises(CameraError) as e:
        Onvif("127.0.0.1", onvif_port, "admin", "wrong").stream_uri()
    assert e.value.auth and "غلط" in str(e.value)
    with pytest.raises(CameraError) as e:
        Onvif("127.0.0.1", onvif_port, "", "").stream_uri()
    assert e.value.auth and "تطلب" in str(e.value)


def test_onvif_unreachable_is_clear():
    # ويندوز يرد «مرفوض» على منفذ مقفل بعد ~2 ث (يعيد المحاولة)، فالمهلة أطول من كذا
    with pytest.raises(CameraError) as e:
        Onvif("127.0.0.1", 1, "a", "b", timeout=8).stream_uri()
    assert not e.value.auth and e.value.refused and "رفضت الاتصال" in str(e.value)


def test_resolve_adds_login_and_accepts_direct_url(onvif_port):
    url = camera.resolve({"host": "127.0.0.1", "port": onvif_port, "user": "admin",
                          "password": "p@ss:w/rd", "quality": "sub"})
    assert url == "rtsp://admin:p%40ss%3Aw%2Frd@127.0.0.1:554/sub"
    assert camera.resolve({"host": "rtsp://cam/x", "user": "u", "password": "p"}) == "rtsp://u:p@cam/x"
    assert camera.resolve({"host": "rtsp://a:b@cam/x", "user": "u", "password": "p"}) == "rtsp://a:b@cam/x"


def test_pick_profile():
    ps = [("main", 2560, 1440), ("sub", 640, 360), ("tiny", 320, 180)]
    assert pick_profile(ps, "sub")[0] == "sub"
    assert pick_profile(ps, "main")[0] == "main"
    assert pick_profile([("t", 320, 180), ("u", 352, 288)], "sub")[0] == "u"


def test_scrub_hides_login():
    url = with_login("rtsp://cam/x", "admin", "p@ss:w/rd")
    text = scrub(f"failed {url} p@ss:w/rd", "p@ss:w/rd")
    assert "p@ss" not in text and "p%40ss" not in text and "admin" not in text


# ---------- الخدمة ----------
CONFIG = {"host": "192.168.1.50", "port": 80, "user": "u", "password": "secret", "quality": "sub"}


class Source:
    """مصدر صور وهمي: كل نداء = بث جديد."""
    def __init__(self, error=None, count=None):
        self.error, self.count = error, count
        self.opened = 0
        self.running = 0

    def __call__(self, url, max_width):
        assert url == "rtsp://resolved"
        self.opened += 1
        if self.error:
            raise self.error
        return self._gen()

    def _gen(self):
        self.running += 1
        try:
            i = 0
            while self.count is None or i < self.count:
                i += 1
                yield jpeg((i % 255, 0, 0))
                time.sleep(0.02)
        finally:
            self.running -= 1


def service(src, resolver=lambda c: "rtsp://resolved"):
    changes = []
    cam = CameraService(on_change=lambda: changes.append(1), resolver=resolver, frames=src)
    return cam, changes


def get(url, timeout=3):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.status, r.headers.get("Content-Type"), r.read()


def test_still_by_default_no_stream_running():
    src = Source()
    cam, _ = service(src)
    try:
        assert cam.info() is None                       # مطفية
        cam.configure(CONFIG)
        assert cam.info()["state"] == "idle" and cam.info()["live_url"] is None
        assert cam.grab_still()
        assert wait(lambda: cam.state == "still")
        assert wait(lambda: src.running == 0)          # صورة وحدة ثم يقفل البث
        info = cam.info()
        assert info["still"].startswith("http://127.0.0.1:") and info["live_url"] is None
        status, ctype, body = get(info["still"])
        assert status == 200 and ctype == "image/jpeg" and body[:2] == b"\xff\xd8"
        assert "secret" not in str(info) and "192.168" not in str(info)
    finally:
        cam.close()


def test_server_rejects_wrong_token_and_listens_on_localhost_only():
    cam, _ = service(Source())
    try:
        cam.configure(CONFIG)
        assert cam.server.server_address[0] == "127.0.0.1"
        port = cam.server.server_address[1]
        for path in ("/still/wrong/1.jpg", "/live/wrong/1", "/", f"/x/{cam.token}"):
            with pytest.raises(urllib.error.HTTPError) as e:
                get(f"http://127.0.0.1:{port}{path}")
            assert e.value.code == 404
    finally:
        cam.close()


def test_live_only_while_watched_then_back_to_still():
    src = Source()
    cam, _ = service(src)
    try:
        cam.configure(CONFIG)
        with pytest.raises(urllib.error.HTTPError):          # بدون طلب: ما فيه بث
            get(f"{cam.base()}/live/{cam.token}/0")
        assert cam.set_live(True)
        url = cam.info()["live_url"]
        r = urllib.request.urlopen(url, timeout=5)
        assert r.headers["Content-Type"].startswith("multipart/x-mixed-replace")
        chunk = r.read(4000)
        assert b"--hatchframe" in chunk and b"\xff\xd8" in chunk
        assert wait(lambda: cam.state == "live")
        assert src.running == 1
        r.close()                                           # الصفحة قفلت
        assert wait(lambda: src.running == 0, timeout=6)    # يوقف بعد ثانيتين
        assert cam.live                                     # لين بايثون يرجعه
        cam.set_live(False)
        assert cam.state == "still" and cam.still           # آخر صورة صارت الثابتة
    finally:
        cam.close()


def test_live_stops_when_turned_off():
    src = Source()
    cam, _ = service(src)
    try:
        cam.configure(CONFIG)
        cam.set_live(True)
        r = urllib.request.urlopen(cam.info()["live_url"], timeout=5)
        r.read(2000)
        assert wait(lambda: src.running == 1)
        cam.set_live(False)
        assert wait(lambda: src.running == 0)
        assert cam.info()["live_url"] is None
        r.close()
    finally:
        cam.close()


def test_auth_error_and_scrubbed_messages():
    cam, _ = service(Source(error=CameraError("ما انفتح البث rtsp://u:secret@x", auth=True)))
    try:
        cam.configure(CONFIG)
        cam.grab_still()
        assert wait(lambda: cam.state == "auth")
        assert "secret" not in cam.error
        cam.configure(dict(CONFIG, password="new"))         # إعدادات جديدة: يبدأ من جديد
        assert cam.state == "idle" and cam.error == ""
    finally:
        cam.close()


def test_errors_never_raise_and_resolver_errors_shown():
    def bad(_):
        raise CameraError("ما قدرت أوصل للكاميرا على 192.168.1.50:80")
    cam, _ = service(Source(), resolver=bad)
    try:
        cam.configure(CONFIG)
        cam.grab_still()
        assert wait(lambda: cam.state == "error")
        assert "ما قدرت أوصل" in cam.error
        cam.set_live(True)
        r = urllib.request.urlopen(cam.info()["live_url"], timeout=5)
        assert wait(lambda: cam.state == "error" and not cam.live)
        r.close()
    finally:
        cam.close()


def test_real_decoder_reads_video_file(tmp_path):
    """PyAV حقيقي على ملف فيديو (بدل كاميرا)."""
    av = pytest.importorskip("av")
    path = str(tmp_path / "v.mp4")
    with av.open(path, "w") as out:
        st = out.add_stream("mpeg4", rate=10)
        st.codec_context.width, st.codec_context.height = 1280, 720
        st.codec_context.pix_fmt = "yuv420p"
        from PIL import Image
        for i in range(5):
            frame = av.VideoFrame.from_image(Image.new("RGB", (1280, 720), (i * 40, 80, 120)))
            for p in st.encode(frame):
                out.mux(p)
        for p in st.encode():
            out.mux(p)
    frames = list(camera.av_frames(path, 960))
    assert len(frames) == 5
    from PIL import Image
    img = Image.open(io.BytesIO(frames[0]))
    assert img.size == (960, 540) and img.format == "JPEG"
    with pytest.raises(CameraError):
        list(camera.av_frames(str(tmp_path / "missing.mp4"), 960))


def test_refused_port_tries_known_onvif_ports(onvif_port, monkeypatch):
    """الكاميرا على 2020: إذا المنفذ المحفوظ مرفوض، يجرب المنافذ المعروفة ويرجع المنفذ اللي اشتغل."""
    import socket
    s = socket.socket(); s.bind(("127.0.0.1", 0)); closed = s.getsockname()[1]; s.close()
    monkeypatch.setattr(camera, "ONVIF_PORTS", [closed + 0, onvif_port])
    url = camera.resolve({"host": "127.0.0.1", "port": closed, "user": "admin",
                          "password": "p@ss:w/rd", "quality": "sub"})
    assert url == ("rtsp://admin:p%40ss%3Aw%2Frd@127.0.0.1:554/sub", onvif_port)
    with pytest.raises(CameraError) as e:
        Onvif("127.0.0.1", closed, "a", "b").stream_uri()
    assert e.value.refused and "رفضت الاتصال على المنفذ" in str(e.value)
    monkeypatch.setattr(camera, "ONVIF_PORTS", [closed])
    with pytest.raises(CameraError) as e:
        camera.resolve({"host": "127.0.0.1", "port": closed, "user": "a", "password": "b"})
    assert "كل منافذ ONVIF" in str(e.value)


def test_found_port_is_saved(onvif_port):
    cam = CameraService(resolver=lambda c: ("rtsp://resolved", 2020), frames=Source())
    try:
        cam.configure(CONFIG)
        cam.grab_still()
        assert wait(lambda: cam.state == "still")
        assert cam.found_port == 2020
    finally:
        cam.close()


# ---------- كاميرا تطلب دخول HTTP Digest (مثل Dahua وImou) ----------
class FakeDahua(http.server.BaseHTTPRequestHandler):
    user, password, realm, nonce = "admin", "pass:123", "Login to camera", "abc123nonce"

    def log_message(self, *a):
        pass

    def _digest_ok(self):
        h = self.headers.get("Authorization") or ""
        if not h.startswith("Digest "):
            return False
        f = dict(re.findall(r'(\w+)="?([^",]*)"?', h[7:]))
        md5 = lambda x: hashlib.md5(x.encode()).hexdigest()
        ha1 = md5(f"{self.user}:{self.realm}:{self.password}")
        ha2 = md5(f"POST:{f.get('uri')}")
        want = md5(f"{ha1}:{f.get('nonce')}:{f.get('nc')}:{f.get('cnonce')}:{f.get('qop')}:{ha2}")
        return f.get("username") == self.user and f.get("response") == want

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        port = self.server.server_address[1]
        if "GetSystemDateAndTime" not in body and not self._digest_ok():
            self.send_response(401)
            self.send_header("WWW-Authenticate",
                             f'Digest realm="{self.realm}", qop="auth", nonce="{self.nonce}", opaque=""')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if "GetSystemDateAndTime" in body:
            inner = "<tds:GetSystemDateAndTimeResponse/>"
        elif "GetCapabilities" in body:
            inner = (f"<tds:GetCapabilitiesResponse><tds:Capabilities><tt:Media><tt:XAddr>"
                     f"http://127.0.0.1:{port}/onvif/media_service</tt:XAddr></tt:Media>"
                     f"</tds:Capabilities></tds:GetCapabilitiesResponse>")
        elif "GetProfiles" in body:
            inner = ('<trt:GetProfilesResponse><trt:Profiles token="MediaProfile00000">'
                     "<tt:VideoEncoderConfiguration><tt:Resolution><tt:Width>2560</tt:Width>"
                     "<tt:Height>1440</tt:Height></tt:Resolution></tt:VideoEncoderConfiguration>"
                     "</trt:Profiles></trt:GetProfilesResponse>")
        else:
            inner = ("<trt:GetStreamUriResponse><trt:MediaUri><tt:Uri>rtsp://127.0.0.1:554/cam/"
                     "realmonitor?channel=1&amp;subtype=0&amp;unicast=true&amp;proto=Onvif</tt:Uri>"
                     "</trt:MediaUri></trt:GetStreamUriResponse>")
        FakeOnvif._ok(self, inner)


@pytest.fixture
def dahua_port():
    srv = http.server.HTTPServer(("127.0.0.1", 0), FakeDahua)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def test_http_digest_camera(dahua_port):
    url = camera.resolve({"host": "127.0.0.1", "port": dahua_port, "user": "admin",
                          "password": "pass:123", "quality": "sub"})
    assert url == ("rtsp://admin:pass%3A123@127.0.0.1:554/cam/realmonitor"
                   "?channel=1&subtype=0&unicast=true&proto=Onvif")
    with pytest.raises(CameraError) as e:
        camera.resolve({"host": "127.0.0.1", "port": dahua_port, "user": "admin",
                        "password": "wrong", "quality": "sub"})
    assert e.value.auth


def test_silent_port_then_working_port(dahua_port, monkeypatch):
    """منفذ ما يرد (محجوب) ما يوقف البحث: يكمل للمنافذ الثانية."""
    silent = socket_listening_silently()
    monkeypatch.setattr(camera, "ONVIF_PORTS", [dahua_port])
    monkeypatch.setattr(camera, "TIMEOUT", 1)
    url = camera.resolve({"host": "127.0.0.1", "port": silent.getsockname()[1], "user": "admin",
                          "password": "pass:123"})
    assert url[1] == dahua_port
    silent.close()


def socket_listening_silently():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(0)                 # يقبل الاتصال وما يرد أبداً
    return s


# ---------- التسجيل ----------
def _make_ts(path, frames=60, fps=15, gop=15, bf=0):
    """فيديو H.264 صغير (مثل بث الكاميرا) للاختبار."""
    import av
    from PIL import Image
    out = av.open(path, "w", format="mpegts")
    st = out.add_stream("libx264", rate=fps)
    cc = st.codec_context
    cc.width, cc.height, cc.pix_fmt = 160, 96, "yuv420p"
    cc.options = {"g": str(gop), "bf": str(bf)}
    for i in range(frames):
        v = (i * 4) % 255
        fr = av.VideoFrame.from_image(Image.new("RGB", (160, 96), (v, v, v)))
        for pkt in st.encode(fr):
            out.mux(pkt)
    for pkt in st.encode():
        out.mux(pkt)
    out.close()


def _count_frames(path):
    import av
    with av.open(path) as c:
        return sum(1 for _ in c.decode(video=0))


def test_recorder_saves_stream_without_reencoding(tmp_path):
    from camera import Recorder, av_frames
    src = str(tmp_path / "cam.ts")
    _make_ts(src)
    rec = Recorder()
    out = str(tmp_path / "rec" / "فيديو.mp4")
    assert rec.start(out) and rec.active and not rec.start(out)
    shown = list(av_frames(src, 160, sink=rec.feed))
    assert shown                                       # العرض ما تأثر
    path, err = rec.stop()
    assert path == out and err == "" and not rec.active
    assert _count_frames(out) == 60                    # كل الإطارات انحفظت
    assert rec.stop() == (None, "")                    # إيقاف ثاني ما يسوي شي


def test_recorder_starts_at_keyframe_and_handles_empty(tmp_path):
    from camera import Recorder, av_frames
    import av
    src = str(tmp_path / "cam.ts")
    _make_ts(src, frames=45, gop=15)
    rec = Recorder()
    out = str(tmp_path / "late.mp4")
    seen = [0]

    def sink(pkt, st):                                 # يبدأ التسجيل في نص البث (مو على إطار مفتاحي)
        seen[0] += 1
        if seen[0] == 5:
            rec.start(out)
        rec.feed(pkt, st)
    list(av_frames(src, 160, sink=sink))
    path, err = rec.stop()
    assert path == out and not err
    n = _count_frames(out)
    assert n == 30                                     # من الإطار المفتاحي الجاي (16) للآخر
    with av.open(out) as c:
        first = next(c.demux(video=0))
        assert first.is_keyframe
    rec2 = Recorder()
    rec2.start(str(tmp_path / "none.mp4"))
    assert rec2.stop() == (None, "ما وصلت صورة من الكاميرا أثناء التسجيل")
    assert not os.path.exists(tmp_path / "none.mp4")


def test_recorder_handles_b_frames(tmp_path):
    from camera import Recorder, av_frames
    src = str(tmp_path / "cam.ts")
    _make_ts(src, frames=50, bf=2)
    rec = Recorder()
    out = str(tmp_path / "b.mp4")
    rec.start(out)
    list(av_frames(src, 160, sink=rec.feed))
    assert rec.stop() == (out, "")
    assert _count_frames(out) == 50


def test_snapshot_for_log_saves_file_without_changing_state(tmp_path):
    cam = CameraService(resolver=lambda c: ("rtsp://resolved", 2020), frames=Source())
    try:
        cam.configure(CONFIG)
        before = cam.state
        done = []
        path = str(tmp_path / "snaps" / "20261221-214200-000.jpg")
        assert cam.snapshot_to(path, done=lambda p, ok: done.append(ok))
        assert wait(lambda: done)
        assert done == [True] and open(path, "rb").read()[:2] == b"\xff\xd8"
        assert cam.state == before                    # الواجهة ما تتأثر
    finally:
        cam.close()


def test_prune_snaps_keeps_newest(tmp_path):
    import camhub
    for i in range(6):
        (tmp_path / f"20261221-2142{i:02d}-000.jpg").write_bytes(b"x")
    (tmp_path / "other.txt").write_text("x")
    camhub.prune_snaps(keep=2, folder=str(tmp_path))
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "20261221-214204-000.jpg", "20261221-214205-000.jpg", "other.txt"]
    assert camhub.snap_path("../../x.jpg") is None and camhub.snap_path("a.jpg") is None


def test_snap_names_are_unique_and_ordered():
    import datetime
    import camhub
    t = datetime.datetime(2026, 12, 21, 21, 42, 0, 5000)
    camhub._last_snap[0] = ""
    names = [camhub.snap_name(t) for _ in range(3)]
    assert names == sorted(set(names)) and len(set(names)) == 3
    assert names[0] == "20261221-214200-005.jpg" and names[2] == "20261221-214200-007.jpg"
    back = camhub.snap_name(t - datetime.timedelta(hours=5))   # الساعة رجعت: بدون تعليق
    assert back == "20261221-214200-008.jpg"


def test_auto_clip_logs_without_popups(garage_home):
    import camhub
    from settings import Settings
    from oplog import OpLog

    class Svc:
        recording, state, config = False, "live", {"host": "x"}

        def start_recording(self, path):
            self.recording, self.path = True, path
            return True

        def stop_recording(self):
            self.recording = False
            return self.path, ""

    timers, events = [], []
    s = Settings()
    s["cameras"] = [{"id": "1", "name": "المدخل", "host": "x", "port": 2020, "quality": "sub", "enabled": True}]
    hub = camhub.CameraHub(s, None, "svc", post=lambda e: None, after=lambda sec, fn: timers.append((sec, fn)),
                           log=OpLog(), clock=time.time, factory=lambda **kw: Svc())
    hub.services["1"] = svc = Svc()
    hub.on_record = lambda *a: events.append(a)
    path = hub.clip(10)
    assert path and "الباب انفتح" in path and timers[0][0] == 10
    assert hub.clip(10) is None                      # شغال تسجيل: ما يقاطعه
    timers[0][1]()
    assert not svc.recording and events == []        # بدون رسائل
    last = hub.log.entries()[1][-1]
    assert last["a"] == "مقطع المدخل" and last["st"] == "ok" and last["d"].endswith(".mp4")


def test_stream_errors_are_clear_and_hide_credentials():
    import camera
    url = "rtsp://user:secret@192.168.2.152:554/stream1"
    t = camera.stream_error(url, OSError(138, f"Error number -138 occurred: '{url}'"))
    assert "ما ردت" in t and "192.168.2.152:554" in t and "secret" not in t
    assert "رفضت" in camera.stream_error(url, ConnectionRefusedError(10061, "refused"))
    assert "طريق" in camera.stream_error(url, OSError(10065, "x"))
    assert "هالبث" in camera.stream_error(url, Exception("Server returned 404 Not Found"))
    other = camera.stream_error(url, Exception(f"weird '{url}'"))
    assert "secret" not in other and other.startswith("ما انفتح البث")
