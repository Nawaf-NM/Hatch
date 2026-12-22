"""تخفيف الذاكرة وقت الخمول: يرجّع لويندوز الصفحات اللي البرنامج ما يستخدمها.
ويندوز يرجعها لوحده لما يحتاجها البرنامج، فما فيه أي خطر على الشغل."""
import gc
import sys


def trim():
    """يرجع True إذا نجح التخفيف (ويندوز فقط)."""
    gc.collect()
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        kernel32, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi.EmptyWorkingSet.argtypes = [ctypes.c_void_p]
        return bool(psapi.EmptyWorkingSet(kernel32.GetCurrentProcess()))
    except (OSError, AttributeError):
        return False
