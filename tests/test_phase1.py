import json
import sys
import types

import pytest

import autostart
import hotkeys
from settings import Settings
from tray import COLORS, make_image


@pytest.mark.parametrize("combo,expected", [
    ("Ctrl+Alt+O", (0x3, ord("O"))),
    ("ctrl + alt + q", (0x3, ord("Q"))),
    ("Ctrl+Shift+F5", (0x6, 0x74)),
    ("Win+Alt+1", (0x9, ord("1"))),
])
def test_hotkey_parse(combo, expected):
    assert hotkeys.parse(combo) == expected


@pytest.mark.parametrize("combo", ["O", "Ctrl+", "Foo+O", "Ctrl+Alt+ض", "Ctrl+F30"])
def test_hotkey_parse_errors(combo):
    with pytest.raises(ValueError):
        hotkeys.parse(combo)


def test_hotkey_normalize():
    assert hotkeys.normalize("alt+ctrl+o") == "Ctrl+Alt+O"
    assert hotkeys.normalize("ctrl+alt+f5") == "Ctrl+Alt+F5"


def test_settings_roundtrip_and_no_credentials(garage_home):
    s = Settings()
    s["min_interval"] = 2.0
    s["hotkeys"]["open"] = "Ctrl+Alt+P"
    with pytest.raises(KeyError):
        s["password"] = "nope"
    s.save()
    raw = json.loads((garage_home / "settings.json").read_text(encoding="utf-8"))
    assert "password" not in raw and "email" not in raw
    s2 = Settings()
    assert s2["min_interval"] == 2.0 and s2["hotkeys"]["open"] == "Ctrl+Alt+P"
    assert s2["hotkeys"]["close"] == "Ctrl+Alt+C"


def test_settings_corrupt_file(garage_home):
    (garage_home / "settings.json").write_text("{bad", encoding="utf-8")
    s = Settings()
    assert s["alert_minutes"] == 10
    assert (garage_home / "settings.json.bad").exists()


def test_settings_ignores_injected_credentials(garage_home):
    (garage_home / "settings.json").write_text(json.dumps({"password": "x", "autostart": True}))
    s = Settings()
    assert "password" not in s.data and s["autostart"] is True


class FakeWinreg(types.SimpleNamespace):
    def __init__(self):
        super().__init__(HKEY_CURRENT_USER=1, KEY_SET_VALUE=2, REG_SZ=1, values={})

    class _Key:
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def OpenKey(self, root, path, *a):
        assert root == 1 and path == autostart.RUN_KEY   # HKCU فقط
        return self._Key()

    def QueryValueEx(self, key, name):
        if name not in self.values:
            raise FileNotFoundError
        return self.values[name], 1

    def SetValueEx(self, key, name, _, kind, value):
        self.values[name] = value

    def DeleteValue(self, key, name):
        if name not in self.values:
            raise FileNotFoundError
        del self.values[name]


def test_autostart(monkeypatch):
    reg = FakeWinreg()
    monkeypatch.setattr(autostart, "_winreg", lambda: reg)
    assert not autostart.is_enabled()
    autostart.set_enabled(True)
    assert autostart.is_enabled() and reg.values["Hatch"].endswith("--hidden")
    autostart.set_enabled(False)
    autostart.set_enabled(False)          # مرتين بدون خطأ
    assert not autostart.is_enabled()


def test_autostart_frozen_command(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\Apps\hatch.exe")
    assert autostart.command() == r'"C:\Apps\hatch.exe" --hidden'


def test_tray_images_have_state_colors():
    for state, color in COLORS.items():
        img = make_image(color)
        assert img.size == (64, 64)
        r, g, b, a = img.getpixel((6, 32))
        assert "#%02x%02x%02x" % (r, g, b) == color and a == 255
