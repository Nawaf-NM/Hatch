"""نقطة الدخول.
  hatch.exe                 الواجهة (نسخة واحدة فقط؛ تشغيلها مرة ثانية يُظهر النافذة)
  hatch.exe --hidden        الواجهة مخفية في شريط المهام
  hatch.exe open|close|stop|quarter|half
      إذا البرنامج شغال: يمرر الأمر له. وإلا: يتصل ويرسل ثم يخرج.
رمز الخروج: 0 نجح، 1 فشل، 2 لم يُرسل، 3 أُلغي بأمر أحدث."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ipc  # noqa: E402

COMMANDS = ("open", "close", "stop", "quarter", "half")
USAGE = "الاستخدام: hatch.exe [open|close|stop|quarter|half] [--hidden]"


def exit_code(ok, sent=True):
    if ok is None:
        return 3
    if ok:
        return 0
    return 1 if sent else 2


def show_message(text, error=True):
    """stdout إن وُجد، ونافذة ويندوز عند الفشل (exe بدون كونسول)."""
    if sys.stdout:
        try:
            print(text)
        except Exception:
            pass
    if error and sys.platform == "win32" and getattr(sys, "frozen", False):
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, "Hatch", 0x10 | 0x40000)


def oneshot(cmd, backend=None, keyring_module=None):
    """البرنامج مو شغال: يتصل ويرسل ثم يخرج. يرجع (ok, message, sent)."""
    from core import NAMES, PARTIAL, Controller, manual_seconds, partial_seconds
    from oplog import OpLog
    from settings import SERVICE, Settings
    import json
    if keyring_module is None:
        import keyring as keyring_module

    log = OpLog()
    try:
        lock = ipc.bind_exclusive(ipc.ONESHOT_PORT)   # يمنع أمرين متزامنين (ضغط مزدوج)
    except OSError:
        log.write(cmd, "cli", "rejected", "فيه أمر ثاني قيد التنفيذ")
        return False, "فيه أمر ثاني قيد التنفيذ", False
    try:
        saved = keyring_module.get_password(SERVICE, "login")
        if not saved:
            log.write(cmd, "cli", "rejected", "لم يُسجَّل الدخول")
            return False, "افتح البرنامج وسجّل الدخول أول مرة", False
        login = json.loads(saved)
        log.add_secrets(login.get("email"), login.get("password"))
        settings = Settings()
        try:
            seconds = partial_seconds(cmd, settings["full_open_seconds"], lambda: manual_seconds(
                keyring_module.get_password(SERVICE, "seconds") or "3"),
                {"quarter": settings["quarter_seconds"], "half": settings["half_seconds"]})
        except ValueError as e:
            log.write(cmd, "cli", "rejected", str(e))
            return False, str(e), False
        controller = Controller(backend, min_interval=0)
        controller.on_result(log.on_result)
        try:
            controller.send(cmd, "cli", login, seconds).result(timeout=ipc.REPLY_TIMEOUT)
            message = "انرسل الفتح ثم الإيقاف" if cmd in PARTIAL else f"انرسل أمر {NAMES[cmd]}"
            return True, message, True
        except Exception as e:
            text = f"{type(e).__name__}: {e}"
            if cmd in PARTIAL:
                text += "\nراقب الباب"
            for secret in log.secrets:
                text = text.replace(secret, "***")
            return False, text, True
        finally:
            controller.shutdown()
    finally:
        lock.close()


def run_command(cmd, **oneshot_kw):
    if cmd not in COMMANDS:
        show_message(USAGE)
        return 2
    try:
        ok, message = ipc.send(cmd)
        sent = True     # النسخة الشغالة تتولى السجل والتفاصيل
    except ipc.NotRunning:
        ok, message, sent = oneshot(cmd, **oneshot_kw)
    except Exception as e:
        ok, message, sent = False, f"ما قدرت أمرر الأمر للبرنامج: {e}", False
    show_message(message, error=ok is False)
    return exit_code(ok, sent)


def run_gui(hidden, restarted=False):
    server = None
    if restarted:                          # بعد تحديث: ننتظر النسخة القديمة تقفل
        import time
        for _ in range(60):
            try:
                server = ipc.IpcServer()
                break
            except OSError:
                time.sleep(0.25)
    try:
        server = server or ipc.IpcServer()
    except OSError:
        try:
            ipc.send("show", timeout=5)
            return 0                       # نسخة شغالة: أظهرناها ونخرج
        except ipc.NotRunning:
            pass                           # المنفذ تحرر للتو
        except Exception:
            show_message(f"المنفذ {ipc.PORT} مستخدم من برنامج آخر. "
                         "البرنامج سيعمل بدون أوامر سطر الأوامر.")
    from app import App
    App(start_hidden=hidden, server=server).run()
    return 0


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    if args:
        return run_command(args[0].lower())
    return run_gui("--hidden" in argv, restarted="--restart" in argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
