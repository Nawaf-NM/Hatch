"""تمرير أوامر سطر الأوامر للنسخة الشغالة عبر socket محلي.
- الربط على 127.0.0.1 فقط (لا شيء يُفتح على الشبكة أو الإنترنت).
- كل طلب يحمل رمزاً سرياً من ملف في %APPDATA%\\Hatch، فلا تقبل إلا برامج المستخدم نفسه.
- ربط المنفذ نفسه يمنع تشغيل نسختين من الواجهة.
البروتوكول: سطر JSON واحد {"token","cmd"} والرد سطر JSON {"ok","message"}."""
import json
import os
import secrets
import socket
import sys
import threading

from settings import app_dir

HOST = "127.0.0.1"
PORT = 47613            # الواجهة
ONESHOT_PORT = 47614    # قفل يمنع تشغيل أمرين من سطر الأوامر بنفس الوقت
ALLOWED = {"open", "close", "stop", "quarter", "half", "show"}
MAX_REQUEST = 1024
REPLY_TIMEOUT = 200


def token_path():
    return os.path.join(app_dir(), "ipc.token")


def bind_exclusive(port):
    """يرجع socket مربوط على 127.0.0.1، أو يرفع OSError إذا المنفذ مأخوذ."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if sys.platform == "win32":
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        s.bind((HOST, port))
    except OSError:
        s.close()
        raise
    return s


class IpcServer:
    def __init__(self, handler=None, port=None):
        """handler(cmd) -> (ok, message). يُستدعى من خيط الطلب."""
        self.handler = handler
        self.sock = bind_exclusive(port or PORT)      # OSError = نسخة أخرى شغالة
        self.sock.listen(5)
        self.token = secrets.token_hex(16)
        with open(token_path(), "w", encoding="ascii") as f:
            f.write(self.token)
        self.running = True
        threading.Thread(target=self._accept, daemon=True, name="ipc").start()

    def _accept(self):
        while self.running:
            try:
                conn, addr = self.sock.accept()
            except OSError:
                break
            if addr[0] != HOST:
                conn.close()
                continue
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        with conn:
            try:
                conn.settimeout(5)
                data = b""
                while b"\n" not in data and len(data) < MAX_REQUEST:
                    chunk = conn.recv(256)
                    if not chunk:
                        break
                    data += chunk
                request = json.loads(data.split(b"\n")[0].decode("utf-8"))
                if not isinstance(request, dict) or not secrets.compare_digest(
                        str(request.get("token", "")), self.token):
                    reply = {"ok": False, "message": "طلب غير مصرح"}
                elif request.get("cmd") not in ALLOWED:
                    reply = {"ok": False, "message": "أمر غير معروف"}
                elif self.handler is None:
                    reply = {"ok": False, "message": "البرنامج يبدأ، حاول بعد لحظة"}
                else:
                    ok, message = self.handler(request["cmd"])
                    reply = {"ok": ok, "message": message}
            except Exception as e:
                reply = {"ok": False, "message": f"طلب غير صالح: {type(e).__name__}"}
            try:
                conn.settimeout(5)
                conn.sendall(json.dumps(reply, ensure_ascii=False).encode("utf-8") + b"\n")
            except OSError:
                pass

    def close(self):
        self.running = False
        try:
            self.sock.shutdown(socket.SHUT_RDWR)    # يوقف accept المعلّق
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass
        try:
            with open(token_path(), encoding="ascii") as f:
                mine = f.read().strip() == self.token
            if mine:
                os.remove(token_path())
        except OSError:
            pass


class NotRunning(Exception):
    """لا توجد نسخة شغالة تستقبل الأوامر."""


def send(cmd, port=None, timeout=REPLY_TIMEOUT):
    """يرسل الأمر للنسخة الشغالة. يرجع (ok, message) أو يرفع NotRunning."""
    try:
        with open(token_path(), encoding="ascii") as f:
            token = f.read().strip()
    except OSError:
        token = ""
    try:
        conn = socket.create_connection((HOST, port or PORT), timeout=3)
    except OSError:
        raise NotRunning()
    with conn:
        conn.settimeout(timeout)
        conn.sendall(json.dumps({"token": token, "cmd": cmd}).encode("utf-8") + b"\n")
        data = b""
        while not data.endswith(b"\n"):
            chunk = conn.recv(4096)
            if not chunk:
                break
            data += chunk
    if not data:
        raise ConnectionError("المنفذ مستخدم من برنامج آخر أو النسخة الشغالة لم ترد")
    reply = json.loads(data.decode("utf-8"))
    return reply.get("ok"), reply.get("message", "")
