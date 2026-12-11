"""Offline test: synthetic music + fake keyboard. Checks the packet format and that the lighting reacts."""
import os
import sys
import types

import numpy as np

sent = []


class FakeDev:
    def __init__(self): self.q = []
    def open_path(self, p): pass

    def write(self, data):
        data = bytes(data)
        assert len(data) == 33 and data[0] == 0
        sent.append(data[1:])
        p = data[1:]
        if p[0] == 0x01:
            self.q.append(bytes([1, 0, 12]) + bytes(29))
        elif p[0] == 0x08:
            self.q.append(bytes(p[:3]) + bytes([77, 88]) + bytes(27))
        else:
            self.q.append(p)  # echo

    def read(self, n, t): return list(self.q.pop(0)) if self.q else []
    def close(self): pass


hid = types.ModuleType("hid")
hid.enumerate = lambda v, p: [{"usage_page": 0xFF60, "usage": 0x61, "product_id": 0xE4F6, "path": b"x",
                               "product_string": "Strike 7"}]
hid.device = FakeDev
sys.modules["hid"] = hid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import strike7_visualizer as m

kb = m.Strike7()
assert kb.protocol_version() == 12
snap = kb.snapshot()
assert snap[m.V_COLOR] == [77, 88] and snap[m.V_BRIGHTNESS] == [77], snap

# Synthetic track: kick at 120 bpm + hi-hat + chord, 48 kHz
rate, fps = 48000, 40
an = m.Analyzer(rate)
mode = m.PulseMode()
t_all = np.arange(rate * 8) / rate
kick = np.zeros_like(t_all)
for b in np.arange(0, 8, 0.5):
    idx = (t_all >= b) & (t_all < b + 0.15)
    tt = t_all[idx] - b
    kick[idx] = np.sin(2 * np.pi * 55 * tt) * np.exp(-tt * 25)
hat = np.random.default_rng(0).normal(0, 0.05, len(t_all)) * ((t_all * 4) % 1 < 0.05)
chord = 0.1 * sum(np.sin(2 * np.pi * f * t_all) for f in (261, 329, 392))
song = (kick + hat + chord).astype(np.float32)

beats, brights = 0, []
for i in range(int(8 * fps)):
    end = int((i + 1) * rate / fps)
    a = an.process(np.pad(song[:end], (4096, 0))[-2048:], i / fps)
    beats += a["beat"]
    out = mode.frame(a, 1 / fps)
    for vid, vals in out.items():
        kb.set(vid, *vals)
    brights.append(out[m.V_BRIGHTNESS][0])

print("beats found:", beats, "(expected about 16)")
print("brightness min/max:", round(min(brights)), round(max(brights)))
sets = [p for p in sent if p[0] == 0x07]
print("set packets:", len(sets), "example:", sets[-1][:5].hex(" "))
assert all(p[1] == 3 and p[2] in (1, 2, 3, 4) for p in sets)
assert 10 <= beats <= 18
assert max(brights) == 255 and min(brights) < 120

# Silence -> the lighting dims
for i in range(80):
    a = an.process(np.zeros(2048, np.float32), 9 + i / fps)
    out = mode.frame(a, 1 / fps)
print("brightness after silence:", round(out[m.V_BRIGHTNESS][0]))

for name in m.MODES:
    md = m.MODES[name]()
    md.frame(an.process(song[:2048], 0.0), 0.025)
print("all modes OK")

kb.restore(snap)
print("restore sent:", [p[:5].hex(" ") for p in sent[-4:]])
