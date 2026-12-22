"""منطق التحكم بالباب: الاتصال الدائم وتنفيذ الأوامر. بدون أي واجهة.

قواعد ثابتة:
- لا إعادة محاولة تلقائية لأي أمر (النبضة المكررة تعكس حركة الباب).
- "إيقاف" مُحاكى: يرسل close أثناء الحركة.
- الفتح الجزئي = open ثم انتظار ثم close، وأي أمر جديد يلغي الجزئي السابق.
"""
import asyncio
import sys
import threading
import time
from concurrent.futures import Future

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

API_URL = "https://iotx-eu.meross.com"  # المكتبة تحول تلقائياً للسيرفر الصحيح

NAMES = {
    "open": "الفتح", "close": "القفل", "stop": "الإيقاف",
    "quarter": "فتح ربع", "half": "فتح نصف", "partial": "فتح جزئي",
}
PARTIAL = ("quarter", "half", "partial")
SOURCES = {
    "ui": "الواجهة", "tray": "الأيقونة", "hotkey": "اختصار",
    "cli": "سطر الأوامر", "alert": "التنبيه", "calibration": "المعايرة",
    "sensor": "الحساس",
}
MAX_PARTIAL_SECONDS = 120
SENSOR_POLL = 30.0     # قراءة احتياطية لحساس الباب (قراءة فقط، لا تحرّك الباب)
FAST_POLL = 2.0        # قراءة أسرع بعد أي أمر
FAST_WINDOW = 60.0     # مدة القراءة السريعة بعد الأمر


def manual_seconds(text):
    """خانة الثواني: نفس شروط النسخة الأصلية (1 إلى 10)."""
    try:
        seconds = float(text)
    except (TypeError, ValueError):
        raise ValueError("اكتب عدد الثواني رقم")
    if not 1 <= seconds <= 10:
        raise ValueError("اختر من 1 إلى 10 ثواني")
    return seconds


def partial_seconds(cmd, full_open, manual, custom=None):
    """مدة الفتح الجزئي. manual: دالة ترجع ثواني الخانة (تُستدعى فقط عند الحاجة).
    custom: ثواني الربع والنص من الإعدادات، ولها الأولوية على المعايرة.
    الربع: الإعدادات، وإلا 25% من المعايرة، وإلا الخانة. النص: الإعدادات، وإلا 50% من المعايرة."""
    custom = custom or {}
    if cmd == "quarter":
        if custom.get("quarter"):
            return custom["quarter"]
        return round(full_open * 0.25, 1) if full_open else manual()
    if cmd == "half":
        if custom.get("half"):
            return custom["half"]
        if not full_open:
            raise ValueError("سوِّ المعايرة أو حدد ثواني النص من الإعدادات")
        return round(full_open * 0.5, 1)
    return None


def clock_text(t=None):
    """5:41 م"""
    lt = time.localtime(t)
    hour = lt.tm_hour % 12 or 12
    return f"{hour}:{lt.tm_min:02d} {'ص' if lt.tm_hour < 12 else 'م'}"


def door_channel(door):
    """رقم الباب: MSG100 فيها باب واحد (0). MSG200 فيها 3 أبواب (1 إلى 3) و0 للقطعة نفسها:
    نستخدم الأول (1)، زي المكتبة."""
    channels = getattr(door, "channels", None) or getattr(door, "_channels", None) or []
    return 0 if len(channels) < 2 else 1


class CommandRejected(Exception):
    """أمر لم يُرسل أصلاً (ضغط مزدوج، مدخل غير صالح...)."""


class MerossBackend:
    """الاتصال الحقيقي بـ Meross، منقول من النسخة الأصلية كما هو."""

    def __init__(self):
        self.session = {}
        self.lock = asyncio.Lock()

    async def connect(self, email, password):
        from meross_iot.http_api import MerossHttpClient
        from meross_iot.manager import MerossManager, TransportMode

        async with self.lock:
            if "door" in self.session:
                return self.session["door"]
            client = await MerossHttpClient.async_from_user_password(
                api_base_url=API_URL, email=email, password=password)
            try:
                manager = MerossManager(http_client=client)
                # داخل البيت: الأمر يروح للقطعة مباشرة عبر الشبكة، وإلا عبر سيرفر Meross
                manager.default_transport_mode = TransportMode.LAN_HTTP_FIRST
                await manager.async_init()
                await manager.async_device_discovery()
                from meross_iot.controller.mixins.garage import GarageOpenerMixin
                doors = manager.find_devices(device_class=GarageOpenerMixin)   # MSG100 أو MSG200...
                if not doors:
                    manager.close()
                    raise RuntimeError("ما لقيت جهاز قراج من Meross في حسابك")
                await doors[0].async_update()
            except BaseException:
                await client.async_logout()
                raise
            self.session.update(client=client, manager=manager, door=doors[0])
            return doors[0]

    async def disconnect(self):
        self.session.pop("door", None)
        if "manager" in self.session:
            self.session.pop("manager").close()
            await self.session.pop("client").async_logout()


class Controller:
    """يملك حلقة asyncio في خيط خاص. كل الدوال العامة آمنة من أي خيط."""

    def __init__(self, backend=None, min_interval=1.0, moving_seconds=15.0,
                 clock=time.monotonic):
        self.backend = backend or MerossBackend()
        self.min_interval = min_interval
        self.moving_seconds = moving_seconds
        self.clock = clock
        self.state = "offline"          # offline | ready | moving | error
        self.message = "غير متصل"
        self.connected = False
        self.last_command = None        # (اسم آخر نبضة أُرسلت: open/close/stop/partial, وقتها)
        self.partial_task = None
        self._listeners = []            # fn(state, message)
        # fn(cmd, source, status, message, seconds)
        # status: ok | failed | rejected (لم يُرسل) | cancelled (أُلغي بأمر أحدث)
        self._result_listeners = []
        self._guard = threading.Lock()
        self._last_accept = float("-inf")
        self._settle_handle = None
        self._settle_message = None
        self.sending = False            # True بس وقت إرسال النبضة (قبل ما ترد القطعة)
        # ---- حساس الباب المدمج في جهاز القراج ----
        self.door_open = None           # True مفتوح / False مغلق / None غير معروف
        self.door_changed_at = None     # وقت آخر تغيّر (time.time)
        self._door_listeners = []       # fn(is_open, changed_at, first)
        self._door = None
        self._poll_task = None
        self._wake = None
        self._fast_until = float("-inf")
        self.poll_interval, self.fast_interval, self.fast_window = SENSOR_POLL, FAST_POLL, FAST_WINDOW
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True,
                         name="meross-loop").start()

    # ---------- مستمعون ----------
    def on_state(self, fn):
        self._listeners.append(fn)

    def on_door(self, fn):
        self._door_listeners.append(fn)

    # ---------- حساس الباب ----------
    async def _attach(self, door):
        """يربط الحساس: إشعارات فورية من المكتبة + قراءة دورية احتياطية."""
        if door is self._door:
            return
        self._door = door
        register = getattr(door, "register_push_notification_handler_coroutine", None)
        if register:
            try:
                register(self._on_push)
            except Exception:
                pass
        self._read_sensor()
        self._wake = asyncio.Event()
        if not self._poll_task or self._poll_task.done():
            self._poll_task = asyncio.ensure_future(self._poll_loop())

    async def _on_push(self, namespace, data, device_internal_id):
        self._read_sensor()

    def _read_sensor(self):
        door = self._door
        if door is None:
            return
        try:
            value = door.get_is_open(channel=door_channel(door))
        except Exception:
            return
        if value is None:
            return
        value = bool(value)
        if value != self.door_open:
            first = self.door_open is None
            self.door_open = value
            self.door_changed_at = time.time()
            if not value and not first:
                self._settle_now()      # الحساس يقول انقفل: الحركة خلصت، ما ننتظر المؤقت
            self._emit_door(first)

    def _emit_door(self, first=False):
        for fn in list(self._door_listeners):
            try:
                fn(self.door_open, self.door_changed_at, first)
            except Exception:
                pass

    async def _poll_loop(self):
        while self._door is not None:
            fast = self.clock() < self._fast_until
            try:
                await asyncio.wait_for(self._wake.wait(),
                                       self.fast_interval if fast else self.poll_interval)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()
            door = self._door
            if door is None:
                break
            try:
                await door.async_update()       # GET فقط: قراءة الحالة
            except Exception:
                continue
            self._read_sensor()

    def _fast_poll(self):
        self._fast_until = self.clock() + self.fast_window
        if self._wake:
            self._wake.set()

    def on_result(self, fn):
        self._result_listeners.append(fn)

    def _set_state(self, state, message=None):
        self.state = state
        if message is not None:
            self.message = message
        for fn in list(self._listeners):
            try:
                fn(self.state, self.message)
            except Exception:
                pass

    def _report(self, cmd, source, status, message, seconds=None):
        for fn in list(self._result_listeners):
            try:
                fn(cmd, source, status, message, seconds)
            except Exception:
                pass

    # ---------- الاتصال ----------
    def connect(self, login):
        """اتصال مسبق عند بدء البرنامج عشان أول ضغطة ما تتأخر."""
        self._set_state("offline", "جاري الاتصال...")
        return asyncio.run_coroutine_threadsafe(self._connect(login), self.loop)

    async def _connect(self, login):
        try:
            door = await self.backend.connect(login["email"], login["password"])
        except Exception:
            self._set_state("error", "ما قدر يتصل")
            raise
        self.connected = True
        await self._attach(door)
        if self.message == "جاري الاتصال...":
            self._set_state("ready", "متصل وجاهز")
        return True

    def disconnect(self, message="غير متصل"):
        async def run():
            self._cancel_partial()
            self.connected = False
            self._door = None
            if self._poll_task:
                self._poll_task.cancel()
            if self.door_open is not None:
                self.door_open = self.door_changed_at = None
                self._emit_door()
            await self.backend.disconnect()
            self._set_state("offline", message)
        return asyncio.run_coroutine_threadsafe(run(), self.loop)

    def shutdown(self, timeout=5):
        try:
            self.disconnect().result(timeout=timeout)
        except Exception:
            pass
        self.loop.call_soon_threadsafe(self.loop.stop)

    # ---------- الأوامر ----------
    def send(self, cmd, source, login, seconds=None):
        """يرسل أمراً مرة واحدة فقط. يرجع Future بنتيجة True أو استثناء."""
        if cmd not in NAMES:
            return self._reject(cmd, source, f"أمر غير معروف: {cmd}", seconds)
        if cmd in PARTIAL:
            if seconds is None or not 0 < seconds <= MAX_PARTIAL_SECONDS:
                return self._reject(cmd, source, "مدة الفتح الجزئي غير صالحة", seconds)
        if not login:
            return self._reject(cmd, source, "لم يُسجَّل الدخول", seconds)
        with self._guard:
            now = self.clock()
            if now - self._last_accept < self.min_interval:
                return self._reject(cmd, source, "تجاهلت ضغطة مزدوجة", seconds)
            self._last_accept = now
        # مثل النسخة الأصلية: إلغاء الجزئي السابق قبل بدء الأمر الجديد
        self.loop.call_soon_threadsafe(self._cancel_partial)
        return asyncio.run_coroutine_threadsafe(
            self._run(cmd, source, login, seconds), self.loop)

    def _reject(self, cmd, source, message, seconds=None):
        self._report(cmd, source, "rejected", message, seconds)
        future = Future()
        future.set_exception(CommandRejected(message))
        return future

    def _cancel_partial(self):
        if self.partial_task and not self.partial_task.done():
            self.partial_task.cancel()

    def _mark(self, pulse):
        self.last_command = (pulse, time.time())

    async def _run(self, cmd, source, login, seconds):
        name = NAMES[cmd]
        self.sending = True
        self._set_state("moving", "جاري الإرسال...")
        me = asyncio.current_task()
        try:
            door = await self.backend.connect(login["email"], login["password"])
            self.connected = True
            await self._attach(door)
            self._fast_poll()
            if cmd == "open":
                await door.async_open(channel=door_channel(door))
                self._mark("open")
            elif cmd in ("close", "stop"):
                await door.async_close(channel=door_channel(door))
                self._mark(cmd)
            else:
                self._cancel_partial()
                self.partial_task = me
                await door.async_open(channel=door_channel(door))
                self._mark("open")      # لو فشل الإغلاق بعدها، الباب يُعتبر مفتوحاً
                self.sending = False
                self._set_state("moving", f"{name} ({seconds:g} ث)...")
                await asyncio.sleep(seconds)
                await door.async_close(channel=door_channel(door))
                self._mark("partial")
        except asyncio.CancelledError:
            self._report(cmd, source, "cancelled", "أُلغي بأمر أحدث", seconds)
            raise
        except Exception as error:
            text = f"{type(error).__name__}: {error}"
            if cmd in PARTIAL:
                text += "\nراقب الباب"
            self._set_state("error", "ما نجح")
            self._report(cmd, source, "failed", text, seconds)
            raise
        finally:
            self.sending = False
            if self.partial_task is me:
                self.partial_task = None

        if cmd in PARTIAL:
            done = "انرسل الفتح ثم الإيقاف"
        else:
            done = f"انرسل أمر {name}"
        self._set_state("moving", done)
        self._schedule_settle(0 if cmd == "stop" else self.moving_seconds,
                              f"جاهز · آخر أمر: {name} {clock_text()}")
        self._report(cmd, source, "ok", done, seconds)
        return True

    def _schedule_settle(self, delay, message):
        """بعد انتهاء زمن الحركة المتوقع: الحالة ترجع جاهز ويتغير النص أيضاً."""
        if self._settle_handle:
            self._settle_handle.cancel()

        self._settle_message = message
        self._settle_handle = self.loop.call_later(delay, self._settle_now)

    def _settle_now(self):
        """الحركة خلصت (المؤقت انتهى، أو الحساس قال انقفل): نرجع جاهز."""
        if self.state != "moving" or self.partial_task or self.sending or not self._settle_message:
            return
        if self._settle_handle:
            self._settle_handle.cancel()
            self._settle_handle = None
        message, self._settle_message = self._settle_message, None
        self._set_state("ready", message)
