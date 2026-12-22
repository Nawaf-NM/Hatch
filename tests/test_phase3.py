import json
import socket
import threading
import time

import pytest

import ipc
import main
from alert import OpenAlert
from mock_meross import MemoryKeyring, MockBackend, MockDoor
from settings import SERVICE, Settings

LOGIN = json.dumps({"email": "me@example.com", "password": "S3cret!"})


@pytest.fixture
def ports(monkeypatch):
    """منافذ حرة لكل اختبار حتى ما تتعارض."""
    def free():
        s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close()
        return p
    monkeypatch.setattr(ipc, "PORT", free())
    monkeypatch.setattr(ipc, "ONESHOT_PORT", free())


# ---------------- منطق التنبيه ----------------
def test_alert_after_minutes():
    a = OpenAlert(10)
    assert not a.update(("open", 1000.0), 1000 + 599)
    assert a.update(("open", 1000.0), 1000 + 600)
    a.showing = True
    assert not a.update(("open", 1000.0), 1000 + 700)       # ما يتكرر وهو ظاهر


def test_alert_snooze_and_ignore():
    a = OpenAlert(10)
    assert a.update(("open", 0.0), 600)
    a.snooze(600)
    assert not a.update(("open", 0.0), 899)
    assert a.update(("open", 0.0), 900)
    a.ignore()
    assert not a.update(("open", 0.0), 99999)
    assert a.update(("open", 5000.0), 5600)                  # فتح جديد يعيد التنبيه


@pytest.mark.parametrize("last", [None, ("close", 0.0), ("stop", 0.0), ("partial", 0.0)])
def test_no_alert_unless_last_is_open(last):
    assert not OpenAlert(10).update(last, 10 ** 6)


def test_alert_disabled_and_minutes_change():
    assert not OpenAlert(0).update(("open", 0.0), 10 ** 6)
    a = OpenAlert(10)
    a.update(("open", 0.0), 60)
    a.set_minutes(2)
    assert a.update(("open", 0.0), 120)


# ---------------- الـ socket المحلي ----------------
def test_ipc_roundtrip_and_localhost_only(ports):
    calls = []
    server = ipc.IpcServer(lambda c: (calls.append(c) or True, "تم"))
    try:
        assert server.sock.getsockname()[0] == "127.0.0.1"
        assert ipc.send("open") == (True, "تم")
        assert calls == ["open"]
        with pytest.raises(OSError):
            ipc.IpcServer()                     # نسخة ثانية ممنوعة
    finally:
        server.close()
    with pytest.raises(ipc.NotRunning):
        ipc.send("open")


def raw(line):
    with socket.create_connection(("127.0.0.1", ipc.PORT), timeout=3) as c:
        c.sendall(line + b"\n")
        return json.loads(c.recv(4096).decode())


def test_ipc_rejects_bad_token_and_commands(ports):
    calls = []
    server = ipc.IpcServer(lambda c: (calls.append(c) or True, ""))
    try:
        assert raw(json.dumps({"token": "wrong", "cmd": "open"}).encode())["ok"] is False
        assert raw(b"POST / HTTP/1.1")["ok"] is False          # طلب متصفح
        assert raw(json.dumps({"token": server.token, "cmd": "rm -rf"}).encode())["ok"] is False
        assert calls == []
    finally:
        server.close()


def test_ipc_handler_not_ready(ports):
    server = ipc.IpcServer()
    try:
        ok, msg = ipc.send("open")
        assert ok is False and "يبدأ" in msg
    finally:
        server.close()


# ---------------- سطر الأوامر ----------------
def test_cli_forwards_to_running_instance(ports):
    server = ipc.IpcServer(lambda c: (True, f"انرسل {c}"))
    try:
        backend = MockBackend()
        assert main.run_command("close", backend=backend) == 0
        assert backend.connects == 0            # ما اتصل بنفسه
    finally:
        server.close()


def test_cli_oneshot_when_not_running(ports):
    backend = MockBackend()
    kr = MemoryKeyring({(SERVICE, "login"): LOGIN})
    assert main.run_command("open", backend=backend, keyring_module=kr) == 0
    assert backend.door.kinds == ["open"] and backend.disconnects == 1


def test_cli_oneshot_quarter_uses_saved_seconds(ports):
    backend = MockBackend()
    kr = MemoryKeyring({(SERVICE, "login"): LOGIN, (SERVICE, "seconds"): "1"})
    assert main.run_command("quarter", backend=backend, keyring_module=kr) == 0
    d = backend.door.calls
    assert [k for k, _ in d] == ["open", "close"] and 0.95 < d[1][1] - d[0][1] < 1.5


def test_cli_oneshot_rejections(ports, capsys):
    kr = MemoryKeyring({(SERVICE, "login"): LOGIN})
    backend = MockBackend()
    assert main.run_command("half", backend=backend, keyring_module=kr) == 2   # غير معايَر
    assert main.run_command("open", backend=backend, keyring_module=MemoryKeyring()) == 2
    assert main.run_command("explode") == 2
    assert backend.door.kinds == []


def test_cli_oneshot_failure_no_retry_and_no_secrets(ports, capsys):
    backend = MockBackend(MockDoor(fail_on={"open"}))
    kr = MemoryKeyring({(SERVICE, "login"): LOGIN})
    assert main.run_command("open", backend=backend, keyring_module=kr) == 1
    assert backend.door.kinds == ["open"]
    log = open(main.ipc.os.path.join(main.ipc.app_dir(), "hatch.log"), encoding="utf-8-sig").read()
    assert "سطر الأوامر | فشل" in log and "S3cret!" not in log


def test_cli_oneshot_blocks_concurrent_second_press(ports):
    door = MockDoor(delay=0.5)
    kr = MemoryKeyring({(SERVICE, "login"): LOGIN})
    codes = []
    t = threading.Thread(target=lambda: codes.append(
        main.run_command("open", backend=MockBackend(door), keyring_module=kr)))
    t.start()
    time.sleep(0.15)
    assert main.run_command("open", backend=MockBackend(door), keyring_module=kr) == 2
    t.join()
    assert codes == [0] and door.kinds == ["open"]      # نبضة واحدة فقط
