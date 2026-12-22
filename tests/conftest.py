import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))
sys.path.insert(0, HERE)


@pytest.fixture(autouse=True)
def garage_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HATCH_HOME", str(tmp_path))
    return tmp_path


@pytest.fixture(autouse=True)
def no_real_camera(monkeypatch, request):
    """الاختبارات ما تتصل بأي كاميرا حقيقية (الافتراضي 192.168.1.50).
    test_camera يختبر ONVIF على سيرفر وهمي محلي فقط."""
    import camera
    if request.module.__name__ == "test_camera":
        return

    def resolve(config):
        raise camera.CameraError("ما فيه كاميرا في الاختبارات")
    monkeypatch.setattr(camera, "resolve", resolve)
