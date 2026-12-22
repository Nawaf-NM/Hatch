"""رقم الإصدار ومكان الملفات المضمّنة في hatch.exe.

ما فيه تحديث بملفات: كل إصدار جديد = بناء hatch.exe كامل من جديد (build.bat)."""
import os
import sys

BUILD = "1.0.1"                     # إصدار hatch.exe


def bundle_dir():
    """مكان الملفات المضمّنة: داخل hatch.exe (PyInstaller) أو بجانب الكود."""
    return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


def resource(name):
    """ملف مرفق (webui/...)."""
    return os.path.join(bundle_dir(), name)


def version_text():
    return BUILD
