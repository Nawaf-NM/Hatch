"""جهاز Meross وهمي: يسجل كل نبضة ولا يتصل بأي شيء."""
import asyncio
import time


class MockDoor:
    def __init__(self, fail_on=None, delay=0.0, is_open=False):
        self.calls = []            # [(open/close, time)]
        self.fail_on = set(fail_on or ())
        self.delay = delay
        self.is_open = is_open     # حالة الحساس (None = ما يعرف)
        self.updates = 0
        self.handlers = []

    # ---- الحساس ----
    def get_is_open(self, channel=None):
        assert channel == 0
        return self.is_open

    async def async_update(self, timeout=None):
        self.updates += 1          # قراءة فقط، ما تسجل في calls

    def register_push_notification_handler_coroutine(self, coro):
        self.handlers.append(coro)

    async def push(self, is_open):
        """يحاكي إشعار القطعة لما يتغير الحساس."""
        self.is_open = is_open
        for coro in self.handlers:
            await coro("Appliance.GarageDoor.State", {}, "mock")

    async def _pulse(self, kind, channel):
        assert channel == 0
        if self.delay:
            await asyncio.sleep(self.delay)
        self.calls.append((kind, time.monotonic()))
        if kind in self.fail_on:
            raise ConnectionError(f"mock {kind} failed")

    async def async_open(self, channel=None):
        await self._pulse("open", channel)

    async def async_close(self, channel=None):
        await self._pulse("close", channel)

    @property
    def kinds(self):
        return [k for k, _ in self.calls]


class MockBackend:
    def __init__(self, door=None, connect_fails=False):
        self.door = door or MockDoor()
        self.connect_fails = connect_fails
        self.connects = 0
        self.connected = False
        self.disconnects = 0

    async def connect(self, email, password):
        self.connects += 1
        if self.connect_fails:
            raise ConnectionError("mock connect failed")
        self.connected = True
        return self.door

    async def disconnect(self):
        self.disconnects += 1
        self.connected = False


class MemoryKeyring:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def get_password(self, service, key):
        return self.data.get((service, key))

    def set_password(self, service, key, value):
        self.data[(service, key)] = value

    def delete_password(self, service, key):
        self.data.pop((service, key), None)
