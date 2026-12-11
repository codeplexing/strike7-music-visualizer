"""
The keyboard is only checked at startup:
1) No keyboard at startup: visualizer only, and the program never looks for it later.
2) Keyboard at startup: the cable is pulled out while running, and the program carries on.
3) --test still fails clearly without a keyboard.
"""
import io
import os
import sys
import threading
import time
import types
import _thread

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

T0 = time.time()
state = {"plugged": lambda t: False}
writes, enumerations = [], []


class FakeDev:
    def open_path(self, p):
        pass

    def write(self, data):
        if not state["plugged"](time.time() - T0):
            return -1                                       # the cable has been pulled out
        data = bytes(data)
        writes.append(data[1:4])
        self._resp = data[1:] if data[1] != 0x08 else bytes(data[1:4]) + b"\x10\x20" + bytes(27)
        return len(data)

    def read(self, n, timeout):
        return list(self._resp) if getattr(self, "_resp", None) else []

    def close(self):
        pass


def enumerate_devices(v, p):
    enumerations.append(round(time.time() - T0, 1))
    if state["plugged"](time.time() - T0):
        return [{"usage_page": 0xFF60, "usage": 0x61, "product_id": 0xE4F6, "path": b"x", "product_string": "Strike 7"}]
    return []


hid = types.ModuleType("hid")
hid.enumerate = enumerate_devices
hid.device = FakeDev
sys.modules["hid"] = hid

import strike7_visualizer as m

toasts = []
orig_toast = m.Display.toast
m.Display.toast = lambda self, text, seconds=1.8: (toasts.append((round(time.time() - T0, 1), text)),
                                                   orig_toast(self, text, seconds))
os.environ["COLUMNS"], os.environ["LINES"] = "100", "30"


def run(seconds, args):
    global T0
    T0 = time.time()
    toasts.clear(); writes.clear(); enumerations.clear()
    sys.argv = ["x", "--lang", "en"] + args
    real = sys.stdout
    sys.stdout = io.StringIO()
    timer = threading.Timer(seconds, _thread.interrupt_main)
    timer.start()
    try:
        m.main()
    finally:
        timer.cancel()
        out, sys.stdout = sys.stdout.getvalue(), real
    return out


# 1) --test without a keyboard
try:
    run(5, ["--test"])
    raise AssertionError("--test should have failed without a keyboard")
except SystemExit as e:
    assert "Could not find the VIA interface" in str(e)
print("OK: --test fails clearly without a keyboard")

# 2) No keyboard at startup, plugged in after 1 s: must NOT be picked up
state["plugged"] = lambda t: t >= 1.0
out = run(4, ["--demo"])
assert "Keyboard not found" in out and any("keyboard not found" in t for _, t in toasts)
assert enumerations and max(enumerations) < 0.5 and not writes, (enumerations, len(writes))
print(f"OK: without a keyboard at startup it only searches at startup (at {enumerations} s), and nothing is sent later")

# 3) Keyboard at startup, cable pulled out after 2 s
state["plugged"] = lambda t: t < 2.0
out = run(4, ["--demo"])
for t, text in toasts:
    print(f"   {t:4.1f}s  {text}")
assert "Connected to Strike 7" in out
assert any("disconnected" in t for _, t in toasts)
assert max(enumerations) < 0.5, enumerations
assert "Restoring the lighting" not in out, "must not try to restore a disconnected keyboard"
print(f"OK: with a keyboard at startup, pulling the cable is handled ({len(writes)} packets sent before that)")
