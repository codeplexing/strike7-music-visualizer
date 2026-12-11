"""Mouse and keyboard: input parsing, click areas, what clicks do, and the screen language."""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import strike7_visualizer as m

m.set_language("en")

# 1) Input parsing, including sequences that arrive in pieces
inp = m.Input()
inp.buf = "m\x1b[<0;12;1M\x1b[<0;12;1m\x1b[A" + "\x1b[<65;40;10M" + "\x1b[<2;5"
ev = inp.parse()
assert ev == [("key", "m"), ("mouse", 0, 11, 0), ("mouse", 65, 39, 9)], ev
assert inp.buf == "\x1b[<2;5", repr(inp.buf)           # half a sequence waits
inp.buf += ";7MT"
assert inp.parse() == [("mouse", 2, 4, 6), ("key", "t")]
inp.buf = "\x1bx"                                       # a lone Esc key must not hang
assert inp.parse() == [("key", "x")]
print("input: OK")

# 2) Click areas in the grid
COLS, ROWS = 120, 34
cap = m.DemoCapture(); cap.t0 = 0
an, spec, vu, tempo = m.Analyzer(cap.rate), m.Spectrum(cap.rate), m.VUMeter(cap.rate), m.TempoTracker()
disp = m.Display("rainbow", "pulse", cap.name)
ctl = m.Controls("pulse", disp, None, tempo, an, spec)
for k in range(400):
    now = k / 40
    st = cap.latest(4096, now); mono = st.mean(axis=1)
    an.process(mono, now); tempo.onset(an.last_spec, now); spec.update(mono, now, 1 / 40); vu.update(st, now, 1 / 40)
info = lambda: {"title": "Demo - Track", "art": None, "art_id": 0, "art_status": None, "bpm": tempo.bpm,
                "since_beat": 1, "kb_color": (0.5, 1, 1), "kb_connected": False}


def text(grid, y):
    return "".join(c[2] for c in grid[y])


def find(grid, needle):
    for y in reversed(range(len(grid))):
        x = text(grid, y).find(needle)
        if x >= 0:
            return x, y
    raise AssertionError(f"could not find {needle!r}")


def click(needle, btn=0):
    grid = disp.grid(spec, vu, info(), COLS, ROWS)
    x, y = find(grid, needle)
    ctl.handle(("mouse", btn, x + 1, y))
    return disp.grid(spec, vu, info(), COLS, ROWS)


g = disp.grid(spec, vu, info(), COLS, ROWS)
print("top:   ", text(g, 0)[-40:])
print("status:", text(g, ROWS - 2 if len(g) >= ROWS - 1 else -2)[:100])

g = click("mode: pulse ▾")
assert ctl.mode_name == "spin" and isinstance(ctl.mode, m.SpeedMode), ctl.mode_name
assert "▸ mode: spin" in text(g, 1), text(g, 1)
assert "mode: spin ▾" in text(g, 0)
g = click("mode: spin ▾", btn=2)                        # right-click = back
assert ctl.mode_name == "pulse"
g = click("theme: rainbow ▾")
assert disp.theme == "neon" and "theme: neon ▾" in text(g, 0)
g = click("background: cover ▾")
assert disp.bg_mode == "blur"
b0 = tempo.bpm
g = click(" BPM")
assert abs(tempo.bpm - 2 * b0) < 1e-6, (b0, tempo.bpm)
g = click(" BPM", btn=2)
assert abs(tempo.bpm - b0) < 1e-6
s0 = spec.sens
sy = 5
ctl.handle(("mouse", 64, 30, sy))                       # scroll up over the spectrum
assert spec.sens > s0 and an.sens == spec.sens
ctl.handle(("mouse", 65, 30, sy)); ctl.handle(("mouse", 65, 30, sy))
assert spec.sens < s0
ctl.handle(("mouse", 0, 30, sy))                        # a plain click in the spectrum does nothing
ctl.handle(("mouse", 64, 3, ROWS - 3))                  # scrolling outside the spectrum does nothing
for k in "mtbdh+-":
    ctl.handle(("key", k))
print(f"after keys: mode={ctl.mode_name} theme={disp.theme} background={disp.bg_mode} BPM={tempo.bpm:.0f}")
print("clicks and keys: OK")

# 3) Screen language
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "strike7_visualizer.py"),
           encoding="utf-8").read()
keys = set(re.findall(r'tr\("((?:[^"\\]|\\.)*)"', src))
missing = sorted(k for k in keys if k not in m.NB)
assert not missing, f"no Norwegian translation for: {missing}"
outside_table = src.split("\nNB = {")[0] + src.split("\nNB = {")[1].split("\n}\n", 1)[1]
unused = sorted(k for k in m.NB if (f'"{k}"' not in outside_table and f"'{k}'" not in outside_table))
assert not unused, f"unused translations: {unused}"
print(f"all {len(keys)} screen texts have a Norwegian translation")

m.set_language("nb")
g = disp.grid(spec, vu, info(), COLS, ROWS)
assert "MUSIKKLYS" in text(g, 0) and "modus: " in text(g, 0) and "tema: " in text(g, 0), text(g, 0)
ctl.handle(("key", "m"))
assert "▸ modus: " in text(disp.grid(spec, vu, info(), COLS, ROWS), 1)
m.set_language("en")
g = disp.grid(spec, vu, info(), COLS, ROWS)
assert "VISUALIZER" in text(g, 0) and "mode: " in text(g, 0)

for env, want in (({"LANG": "nb_NO.UTF-8"}, "nb"), ({"LANG": "nn_NO.UTF-8"}, "nb"), ({"LANG": "en_US.UTF-8"}, "en"),
                  ({"LANG": "en_NO.UTF-8"}, "en"), ({"LC_ALL": "no_NO", "LANG": "en_US"}, "nb"), ({"LANG": "C"}, "en")):
    saved = {k: os.environ.pop(k, None) for k in ("LC_ALL", "LC_MESSAGES", "LANG")}
    os.environ.update(env)
    got = m.detect_language()
    for k, v in saved.items():
        os.environ.pop(k, None)
        if v is not None:
            os.environ[k] = v
    assert got == want, (env, got)
print("screen language: OK (English by default, Norwegian when the system is Norwegian)")
