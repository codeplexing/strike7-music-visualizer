"""Tempo test: synthetic tracks, uneven frame rate (like a real PC); checks that the BPM is right and stable."""
import os
import sys
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import strike7_visualizer as m

RATE = 48000
rng = np.random.default_rng(1)


def noise(n):
    return rng.normal(0, 1, n).astype(np.float32)


def hit(buf, t, sig):
    i = int(t * RATE)
    j = min(len(buf), i + len(sig))
    if i < len(buf):
        buf[i:j] += sig[: j - i]


def kick():
    tt = np.arange(int(0.18 * RATE)) / RATE
    return np.sin(2 * np.pi * (50 * tt + 3 * (1 - np.exp(-tt * 40)))) * np.exp(-tt * 18)


def snare():
    tt = np.arange(int(0.2 * RATE)) / RATE
    return (noise(len(tt)) * 0.6 + np.sin(2 * np.pi * 190 * tt)) * np.exp(-tt * 20) * 0.7


def chug():
    tt = np.arange(int(0.09 * RATE)) / RATE
    saw = ((tt * 82.4) % 1) * 2 - 1
    return (saw + 0.3 * noise(len(tt))) * np.exp(-tt * 25) * 0.35


def metal(bpm, seconds, halftime=False):
    """Verse: kick on 1 and 3+, 8th-note chugs. Chorus: 16th-note double bass. Snare on 2 and 4 (or 3 in half time)."""
    buf = np.zeros(int(seconds * RATE), np.float32)
    b = 60 / bpm
    beats = int(seconds / b)
    K, S, C = kick(), snare(), chug()
    for i in range(beats):
        t = i * b
        bar, beat = divmod(i, 4)
        chorus = (bar // 8) % 2 == 1
        if chorus:
            for k in range(4):
                hit(buf, t + k * b / 4, K * 0.8)
        elif beat in (0, 2) or (beat == 1 and bar % 2):
            hit(buf, t, K)
            if beat == 2:
                hit(buf, t + b * 0.5, K * 0.7)
        if (halftime and beat == 2) or (not halftime and beat in (1, 3)):
            hit(buf, t, S)
        for k in range(2):
            hit(buf, t + k * b / 2, C)
        # wall of guitar (noise) under everything
    buf += 0.05 * noise(len(buf))
    return buf


def demo(seconds):
    d = m.DemoCapture()
    t = np.arange(int(seconds * RATE)) / RATE
    return d.render(t).mean(axis=1)


def run(name, audio, expect, title_change_at=None):
    an, tempo = m.Analyzer(RATE), m.TempoTracker()
    now, out = 0.05, []
    end = len(audio) / RATE
    last_print = 0
    while now < end:
        i = int(now * RATE)
        mono = audio[max(0, i - 2048): i]
        if len(mono) < 2048:
            mono = np.pad(mono, (2048 - len(mono), 0))
        an.process(mono, now)
        tempo.onset(an.last_spec, now)
        if now - last_print >= 1:
            last_print = now
            out.append(tempo.bpm)
        now += 0.025 + rng.uniform(-0.006, 0.010)      # 33–53 fps, uneven
    vals = [v for v in out if v]
    first = next(i for i, v in enumerate(out) if v) if vals else None
    ok_vals = [v for v in vals if any(abs(v * f / expect - 1) < 0.03 for f in (1, 2, 0.5))]
    jumps = sum(1 for a, b in zip(vals, vals[1:]) if abs(b / a - 1) > 0.05)
    print(f"{name:34s} expected {expect:5.1f} | first answer after {first}s | "
          f"shown: {min(vals):.1f}–{max(vals):.1f} | right (incl. half/double) {len(ok_vals)}/{len(vals)} | jumps {jumps}")
    print("   ", " ".join(f"{v:.0f}" if v else "-" for v in out))
    assert first is not None and first <= 8, f"{name}: did not find the tempo fast enough"
    assert len(ok_vals) == len(vals), f"{name}: showed the wrong tempo"
    return jumps


j = 0
j += run("demo track", demo(60), 124)
j += run("metal 100 BPM, double bass", metal(100, 90), 100)
j += run("metal 87 BPM, double bass", metal(87, 90), 87)
j += run("metal 170 BPM, half time", metal(170, 90, halftime=True), 170)
j += run("metal 140 BPM", metal(140, 90), 140)
j += run("metal 180 BPM", metal(180, 90), 180)
j += run("slow 76 BPM", metal(76, 90), 76)
j += run("metal 120 BPM, half time", metal(120, 90, halftime=True), 120)
print("total jumps:", j)
assert j == 0, "the tempo jumped"
