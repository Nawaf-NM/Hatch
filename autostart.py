"""التشغيل مع الويندوز: مفتاح Run للمستخدم الحالي فقط (HKCU)."""
import os
import sys

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "Hatch"
OLD_VALUE = "Garage"          # قبل الاسم الجديد


def _winreg():
    import winreg
    return winreg


def command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --hidden'
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(pythonw):
        pythonw = sys.executable
    main = os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.py")
    return f'"{pythonw}" "{main}" --hidden'


def is_enabled():
    try:
        reg = _winreg()
        with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY) as key:
            for name in (VALUE, OLD_VALUE):
                try:
                    reg.QueryValueEx(key, name)
                    return True
                except OSError:
                    pass
        return False
    except (OSError, ImportError):
        return False


def set_enabled(enabled):
    reg = _winreg()
    with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_SET_VALUE) as key:
        try:
            reg.DeleteValue(key, OLD_VALUE)
        except (FileNotFoundError, OSError):
            pass
        if enabled:
            reg.SetValueEx(key, VALUE, 0, reg.REG_SZ, command())
        else:
            try:
                reg.DeleteValue(key, VALUE)
            except FileNotFoundError:
                pass
