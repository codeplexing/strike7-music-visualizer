"""
Runs the visualizer on the demo track in virtual time.
- Feeds the diff output through a small terminal emulator and checks that the screen
  ends up exactly like the grid (otherwise there would be garbage on screen).
- Saves screenshots and measures bytes per frame and drawing time.
"""
import os, re, sys, time
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import strike7_visualizer as m

m.set_language("en")

COLS = int(sys.argv[1]) if len(sys.argv) > 1 else 120
ROWS = int(sys.argv[2]) if len(sys.argv) > 2 else 34
theme = sys.argv[3] if len(sys.argv) > 3 else "rainbow"
bg_mode = sys.argv[4] if len(sys.argv) > 4 else "cover"
art_src = sys.argv[5] if len(sys.argv) > 5 else None
try:
    FONT = ImageFont.truetype("DejaVuSansMono.ttf", 16)
except OSError:
    try:
        FONT = ImageFont.truetype("consola.ttf", 16)
    except OSError:
        FONT = ImageFont.load_default()
CW, CH = 10, 20


class VT:
    """Minimal terminal: CUP, SGR (0, 38;2, 48;2, 39, 49), EL (K), ED (J, 2J)."""
    def __init__(s, w, h):
        s.w, s.h = w, h
        s.clear()
    def clear(s):
        s.scr = [[(None, None, " ") for _ in range(s.w)] for _ in range(s.h)]
        s.x = s.y = 0; s.f = s.b = None
    def feed(s, data):
        for tok in re.split(r"(\x1b\[[0-9;?]*[A-Za-z])", data):
            if not tok:
                continue
            if tok.startswith("\x1b["):
                body, cmd = tok[2:-1], tok[-1]
                if cmd == "H":
                    p = [int(v) for v in body.split(";")] if body else [1, 1]
                    s.y, s.x = p[0] - 1, p[1] - 1
                elif cmd == "m":
                    p = [int(v) for v in body.split(";")] if body else [0]
                    if p == [0]: s.f = s.b = None
                    elif p[0] == 38: s.f = tuple(p[2:5])
                    elif p[0] == 48: s.b = tuple(p[2:5])
                    elif p == [39]: s.f = None
                    elif p == [49]: s.b = None
                elif cmd == "K":
                    if s.y < s.h:
                        for x in range(s.x, s.w): s.scr[s.y][x] = (None, None, " ")
                elif cmd == "J":
                    if body == "2": s.clear()
                    else:
                        for y in range(s.y, s.h):
                            for x in range(s.x if y == s.y else 0, s.w): s.scr[y][x] = (None, None, " ")
                continue
            for ch in tok:
                if s.y < s.h and s.x < s.w:
                    s.scr[s.y][s.x] = (s.f, s.b, ch)
                s.x += 1


def norm(cell):
    f, b, ch = cell
    return (f if ch != " " else None, b, ch)


def to_png(grid, path):
    img = Image.new("RGB", (COLS * CW, ROWS * CH), (12, 12, 18))
    d = ImageDraw.Draw(img)
    for y, row in enumerate(grid):
        for x, (f, b, ch) in enumerate(row):
            X, Y = x * CW, y * CH
            f = f or (220, 220, 220)
            if b:
                d.rectangle([X, Y, X + CW - 1, Y + CH - 1], fill=b)
            if ch == "█": d.rectangle([X, Y, X + CW - 1, Y + CH - 1], fill=f)
            elif ch == "▀": d.rectangle([X, Y, X + CW - 1, Y + CH // 2 - 1], fill=f)
            elif ch == "▌": d.rectangle([X, Y, X + CW // 2 - 1, Y + CH - 1], fill=f)
            elif ch == "▐": d.rectangle([X + CW // 2, Y, X + CW - 1, Y + CH - 1], fill=f)
            elif ch in "▁▂▃▄▅▆▇":
                h = (" ▁▂▃▄▅▆▇".index(ch)) * CH // 8
                d.rectangle([X, Y + CH - h, X + CW - 1, Y + CH - 1], fill=f)
            elif ch != " ":
                d.text((X, Y), ch, font=FONT, fill=f)
    img.save(path)


cap = m.DemoCapture(); cap.t0 = 0.0
an, spec, vu, tempo = m.Analyzer(cap.rate), m.Spectrum(cap.rate), m.VUMeter(cap.rate), m.TempoTracker()
mode = m.MODES["pulse"]()
disp = m.Display(theme, "pulse", cap.name); disp.bg_mode = bg_mode; disp.fps = 40.0
art = Image.open(art_src).convert("RGB") if art_src else m.demo_cover()
vt = VT(COLS, ROWS)
kb_state = {m.V_COLOR: (0, 255), m.V_BRIGHTNESS: (128,)}
fps = 40
sizes, times = [], []
shots = {int(s * fps) for s in (12.0, 27.5)}
for k in range(int(30 * fps)):
    now = k / fps
    stereo = cap.latest(spec.n_fft, now)
    mono = stereo.mean(axis=1)
    a = an.process(mono, now)
    tempo.onset(an.last_spec, now)
    kb_state.update(mode.frame(a, 1 / fps))
    spec.update(mono, now, 1 / fps)
    vu.update(stereo, now, 1 / fps)
    h, s = kb_state[m.V_COLOR]
    info = {"title": "Demo - Strike 7 Overdrive", "art": art, "art_id": 1, "bpm": tempo.bpm,
            "since_beat": now - an.last_beat,
            "kb_color": (h / 255, s / 255, kb_state[m.V_BRIGHTNESS][0] / 255), "kb_connected": True}
    t0 = time.perf_counter()
    grid = disp.grid(spec, vu, info, COLS, ROWS)
    data = disp.diff(grid, full=(k == 0))
    times.append(time.perf_counter() - t0)
    sizes.append(len(data.encode()))
    vt.feed(data)
    if k % 50 == 0 or k in shots:
        want = [[norm(c) for c in row] + [(None, None, " ")] * (COLS - len(row)) for row in grid]
        got = [[norm(c) for c in row] for row in vt.scr[:len(grid)]]
        assert got == want, f"the screen differs from the grid in frame {k}"
    if k in shots:
        to_png(grid, f"shot_{theme}_{bg_mode}_{k}.png")
print(f"diff check OK | first frame {sizes[0]/1024:.0f} KB | then average {np.mean(sizes[1:])/1024:.1f} KB, "
      f"max {max(sizes[1:])/1024:.1f} KB | time average {1000*np.mean(times[1:]):.1f} ms, max {1000*max(times[1:]):.1f} ms "
      f"| {np.mean(sizes[1:])*40/1e6:.2f} MB/s at 40 fps")
