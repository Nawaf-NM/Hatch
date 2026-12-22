import time
from concurrent.futures import CancelledError

import pytest

from core import CommandRejected, Controller
from mock_meross import MockBackend, MockDoor

LOGIN = {"email": "x", "password": "y"}


def make(door=None, **kw):
    backend = MockBackend(door or MockDoor())
    kw.setdefault("min_interval", 0)
    kw.setdefault("moving_seconds", 0.05)
    c = Controller(backend, **kw)
    results = []
    c.on_result(lambda *a: results.append(a))
    return c, backend.door, results


def test_open_close_stop_send_one_pulse_each():
    c, door, _ = make()
    assert c.send("open", "ui", LOGIN).result(2)
    assert c.send("close", "ui", LOGIN).result(2)
    assert c.send("stop", "ui", LOGIN).result(2)
    assert door.kinds == ["open", "close", "close"]      # الإيقاف = close
    assert c.last_command[0] == "stop"


def test_partial_opens_waits_then_closes():
    c, door, _ = make()
    t0 = time.monotonic()
    assert c.send("partial", "ui", LOGIN, seconds=0.3).result(3)
    assert door.kinds == ["open", "close"]
    gap = door.calls[1][1] - door.calls[0][1]
    assert 0.28 <= gap < 0.6
    assert c.last_command[0] == "partial"


def test_new_command_cancels_partial_and_its_close():
    c, door, results = make()
    f = c.send("quarter", "ui", LOGIN, seconds=0.5)
    time.sleep(0.15)
    assert c.send("stop", "hotkey", LOGIN).result(2)
    with pytest.raises(CancelledError):
        f.result(2)
    time.sleep(0.6)
    assert door.kinds == ["open", "close"]   # close واحد فقط، من الإيقاف
    assert any(r[0] == "quarter" and r[2] == "cancelled" for r in results)


def test_new_partial_cancels_old_partial():
    c, door, _ = make()
    f1 = c.send("quarter", "ui", LOGIN, seconds=0.5)
    time.sleep(0.1)
    f2 = c.send("half", "ui", LOGIN, seconds=0.2)
    assert f2.result(2)
    with pytest.raises(CancelledError):
        f1.result(1)
    time.sleep(0.5)
    assert door.kinds == ["open", "open", "close"]


def test_failure_is_never_retried():
    c, door, results = make(MockDoor(fail_on={"open"}))
    with pytest.raises(ConnectionError):
        c.send("open", "ui", LOGIN).result(2)
    time.sleep(0.2)
    assert door.kinds == ["open"]
    assert c.state == "error"
    assert results[-1][2] == "failed"


def test_partial_close_failure_leaves_door_marked_open():
    c, door, results = make(MockDoor(fail_on={"close"}))
    with pytest.raises(ConnectionError):
        c.send("quarter", "ui", LOGIN, seconds=0.1).result(2)
    assert door.kinds == ["open", "close"]
    assert c.last_command[0] == "open"
    assert "راقب الباب" in results[-1][3]


def test_double_press_rejected():
    c, door, results = make(min_interval=0.5)
    assert c.send("open", "ui", LOGIN).result(2)
    with pytest.raises(CommandRejected):
        c.send("open", "tray", LOGIN).result(1)
    time.sleep(0.55)
    assert c.send("close", "ui", LOGIN).result(2)
    assert door.kinds == ["open", "close"]


def test_invalid_inputs_rejected_without_pulse():
    c, door, _ = make()
    for args in [("half", "ui", LOGIN, None), ("quarter", "ui", LOGIN, 0),
                 ("quarter", "ui", LOGIN, 500), ("explode", "ui", LOGIN, None),
                 ("open", "ui", None, None)]:
        with pytest.raises(CommandRejected):
            c.send(*args).result(1)
    assert door.kinds == []


def test_states():
    c, door, _ = make()
    states = []
    c.on_state(lambda s, m: states.append((s, m)))
    assert c.connect(LOGIN).result(2)
    assert states[-1] == ("ready", "متصل وجاهز")
    c.send("open", "ui", LOGIN).result(2)
    assert c.state == "moving"
    time.sleep(0.15)
    assert c.state == "ready"
    assert c.message.startswith("جاهز · آخر أمر: الفتح ")


def test_connect_failure_state():
    c = Controller(MockBackend(connect_fails=True))
    with pytest.raises(ConnectionError):
        c.connect(LOGIN).result(2)
    assert (c.state, c.message) == ("error", "ما قدر يتصل")


def test_disconnect():
    backend = MockBackend()
    c = Controller(backend)
    c.connect(LOGIN).result(2)
    c.disconnect("انمسحت بيانات الدخول").result(2)
    assert backend.disconnects == 1 and c.state == "offline"


def test_clock_text():
    import time as t
    from core import clock_text
    base = t.mktime((2026, 12, 18, 0, 5, 0, 0, 0, -1))
    assert clock_text(base) == "12:05 ص"
    assert clock_text(base + 17 * 3600 + 36 * 60) == "5:41 م"


def test_status_after_stop_and_partial_settles():
    c, door, _ = make()
    c.send("stop", "ui", LOGIN).result(2)
    time.sleep(0.1)
    assert c.state == "ready" and c.message.startswith("جاهز · آخر أمر: الإيقاف")
    c.send("partial", "ui", LOGIN, seconds=0.1).result(2)
    time.sleep(0.15)
    assert c.state == "ready" and "فتح جزئي" in c.message


# ---------------- حساس الباب ----------------
def wait_for(cond, timeout=2):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_sensor_read_on_connect():
    c, door, _ = make(MockDoor(is_open=False))
    seen = []
    c.on_door(lambda *a: seen.append(a))
    c.connect(LOGIN).result(2)
    assert c.door_open is False and seen[0][0] is False and seen[0][2] is True


def test_sensor_push_updates_immediately():
    c, door, _ = make(MockDoor(is_open=False))
    c.connect(LOGIN).result(2)
    import asyncio
    asyncio.run_coroutine_threadsafe(door.push(True), c.loop).result(1)
    assert c.door_open is True and c.door_changed_at is not None
    asyncio.run_coroutine_threadsafe(door.push(False), c.loop).result(1)
    assert c.door_open is False


def test_sensor_polling_is_read_only():
    c, door, _ = make(MockDoor(is_open=False))
    c.poll_interval = 0.05
    c.connect(LOGIN).result(2)
    door.is_open = True                         # تغيّر بدون إشعار: يلقطه الاستعلام
    assert wait_for(lambda: c.door_open is True)
    assert door.updates >= 1 and door.calls == []   # ولا نبضة واحدة


def test_command_triggers_fast_polling():
    c, door, _ = make(MockDoor(is_open=False))
    c.poll_interval, c.fast_interval = 100, 0.05
    c.connect(LOGIN).result(2)
    before = door.updates
    c.send("open", "ui", LOGIN).result(2)
    door.is_open = True
    assert wait_for(lambda: c.door_open is True, 1)
    assert door.updates > before


def test_sensor_unknown_and_disconnect():
    c, door, _ = make(MockDoor(is_open=None))
    c.connect(LOGIN).result(2)
    assert c.door_open is None
    door.is_open = True
    c.fast_interval = 0.05
    c.loop.call_soon_threadsafe(c._fast_poll)
    assert wait_for(lambda: c.door_open is True)
    c.disconnect().result(2)
    assert c.door_open is None


def test_sending_flag_only_while_pulse_is_sent():
    door = MockDoor()
    door.delay = 0.3
    c, door, _ = make(door, moving_seconds=30)
    seen = []
    c.on_state(lambda s, m: seen.append((s, c.sending)))
    assert c.send("open", "ui", LOGIN).result(3)
    assert ("moving", True) in seen                 # وقت الإرسال
    assert seen[-1] == ("moving", False)            # انرسل: ما عاد «جاري الإرسال»
    assert c.sending is False
    c.shutdown()


def test_sensor_closed_settles_without_waiting():
    """الخطأ القديم: «يتحرك» يبقى مدة الفتح الكاملة حتى لو الحساس قال انقفل."""
    import asyncio
    door = MockDoor()
    door.is_open = True
    c, door, _ = make(door, moving_seconds=60)
    assert c.send("close", "ui", LOGIN).result(3)
    assert c.state == "moving"
    asyncio.run_coroutine_threadsafe(door.push(False), c.loop).result(2)
    end = time.monotonic() + 2
    while c.state != "ready" and time.monotonic() < end:
        time.sleep(0.02)
    assert c.state == "ready" and c.message.startswith("جاهز · آخر أمر: القفل")
    assert door.kinds == ["close"]                  # ما انرسل شي ثاني
    c.shutdown()


def test_sensor_open_does_not_end_movement_early():
    import asyncio
    c, door, _ = make(moving_seconds=60)
    assert c.send("open", "ui", LOGIN).result(3)
    asyncio.run_coroutine_threadsafe(door.push(True), c.loop).result(2)
    time.sleep(0.1)
    assert c.state == "moving"                      # الباب بدأ ينفتح بس، لسه يتحرك
    c.shutdown()


def test_door_channel_single_and_multi_door():
    from core import door_channel

    class D:
        def __init__(self, n):
            self.channels = list(range(n))
    assert door_channel(D(1)) == 0          # MSG100: باب واحد
    assert door_channel(D(4)) == 1          # MSG200: القطعة (0) + 3 أبواب، نستخدم الأول
    assert door_channel(object()) == 0
