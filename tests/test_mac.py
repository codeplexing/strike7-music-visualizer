"""
Tests the Mac parts without a Mac: fakes catap, sounddevice, osascript/pgrep and the
network, and uses a real pseudo-terminal for keyboard/mouse. Runs on Linux and Mac.
"""
import io
import os
import sys
import threading
import time
import types
from dataclasses import dataclass

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import strike7_visualizer as m

m.set_language("en")

m.IS_MAC, m.IS_WINDOWS = True, False
ok = lambda msg: print("OK:", msg)


# ---------------------------------------------------------------- fake catap
@dataclass
class Fmt:
    sample_rate: float
    num_channels: int
    bits_per_sample: int
    is_float: bool


@dataclass
class Buf:
    data: bytes
    frame_count: int
    format: Fmt


class FakeSession:
    def __init__(self, on_buffer, rate=44100):
        self.on_buffer, self.rate, self.running = on_buffer, rate, False

    def start(self):
        self.running = True

        def loop():
            t = 0
            while self.running:
                n = 512
                tt = (np.arange(n) + t) / self.rate
                x = np.stack([0.5 * np.sin(2 * np.pi * 440 * tt), 0.25 * np.sin(2 * np.pi * 440 * tt)], 1)
                self.on_buffer(Buf(x.astype(np.float32).tobytes(), n, Fmt(self.rate, 2, 32, True)))
                t += n
                time.sleep(n / self.rate)
        threading.Thread(target=loop, daemon=True).start()

    def stop(self):
        self.running = False


catap = types.ModuleType("catap")
catap.record_system_audio = lambda on_buffer=None, **k: FakeSession(on_buffer)
sys.modules["catap"] = catap

cap = m.MacTapCapture()
time.sleep(0.3)
x = cap.latest(4096)
assert cap.rate == 44100, cap.rate
assert abs(np.abs(x[:, 0]).max() - 0.5) < 0.01 and abs(np.abs(x[:, 1]).max() - 0.25) < 0.01
cap.close()
ok("Core Audio capture: right sample rate and stereo channels")

# PCM formats
for bits, isf, dt, scale in ((16, False, np.int16, 32767), (32, False, np.int32, 2**31 - 1), (64, True, np.float64, 1.0)):
    raw = (np.array([[0.5, -0.5]] * 4) * scale).astype(dt).tobytes()
    y = m.pcm_to_float(raw, bits, isf, 2)
    assert y.shape == (4, 2) and abs(y[0, 0] - 0.5) < 1e-3 and abs(y[0, 1] + 0.5) < 1e-3, (bits, y[0])
v = int(0.5 * 8388607)
raw24 = bytes([v & 255, (v >> 8) & 255, (v >> 16) & 255]) * 2
assert abs(m.pcm_to_float(raw24, 24, False, 2)[0, 0] - 0.5) < 1e-3
ok("PCM 16/24/32-bit integer and 64-bit float")

# ---------------------------------------------------------------- fake sounddevice + fallback
started = {}


class FakeStream:
    def __init__(self, device, channels, samplerate, dtype, blocksize, callback):
        started.update(device=device, channels=channels, rate=samplerate)
        self.cb = callback

    def start(self):
        self.cb(np.full((512, 2), 0.3, np.float32), 512, None, None)

    def stop(self): pass
    def close(self): pass


sd = types.ModuleType("sounddevice")
sd.query_devices = lambda: [
    {"name": "MacBook Pro Microphone", "max_input_channels": 1, "default_samplerate": 48000},
    {"name": "MacBook Pro Speakers", "max_input_channels": 0, "default_samplerate": 48000},
    {"name": "BlackHole 2ch", "max_input_channels": 2, "default_samplerate": 48000},
]
sd.InputStream = FakeStream
sys.modules["sounddevice"] = sd


class Args:
    demo = False
    audio_device = None


def broken(**k):
    raise RuntimeError("the tap could not be created")


catap.record_system_audio = broken
cap = m.make_capture(Args())
assert isinstance(cap, m.InputDeviceCapture) and started["device"] == 2 and cap.name == "BlackHole 2ch"
assert abs(cap.latest(512)[0, 0] - 0.3) < 1e-6
ok("Core Audio fails → falls back to BlackHole")

sd.query_devices = lambda: [{"name": "MacBook Pro Microphone", "max_input_channels": 1, "default_samplerate": 48000}]
try:
    m.InputDeviceCapture("BlackHole")
    raise AssertionError("should have failed")
except SystemExit as e:
    assert "brew install blackhole-2ch" in str(e) and "MacBook Pro Microphone" in str(e)
ok("clear message when BlackHole is missing")

# ---------------------------------------------------------------- osascript / pgrep
calls = []
scenario = {"running": {"Spotify"}, "spotify": "playing\nMetallica\nSt. Anger\nhttps://i.scdn.co/image/ab67\n",
            "rc": 0, "err": ""}


class R:
    def __init__(self, rc, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


def fake_run(cmd, **k):
    assert cmd[0].startswith("/usr/bin/"), f"must use the full path: {cmd[0]}"
    cmd = [os.path.basename(cmd[0])] + list(cmd[1:])
    calls.append(cmd)
    if cmd[0] == "pgrep":
        return R(0 if cmd[-1] in scenario["running"] else 1)
    if cmd[0] == "osascript":
        script = cmd[-1]
        if 'application "Spotify"' in script:
            return R(scenario["rc"], scenario["spotify"], scenario["err"])
        return R(0, "paused\nAURORA\nRunaway\n\n")
    raise AssertionError(cmd)


m.subprocess.run = fake_run
assert m.mac_now_playing() == ("playing", "Metallica - St. Anger", "https://i.scdn.co/image/ab67", None)
scenario["running"] = set()
assert m.mac_now_playing() == ("none", None, None, None)
assert not any(c[0] == "osascript" for c in calls[-2:]), "must not talk to apps that are not running"
scenario["running"] = {"Spotify", "Music"}
scenario["spotify"] = "stopped\n"
assert m.mac_now_playing() == ("paused", "AURORA - Runaway", None, None)
scenario.update(rc=1, err="execution error: Not authorized to send Apple events to Spotify. (-1743)")
st, _, _, err = m.mac_now_playing()
assert "Automation" in err, err
scenario.update(rc=0, err="", spotify="playing\nBand\nTrack\nhttps://i.scdn.co/image/xyz\n")
ok("Spotify/Music via AppleScript, including paused, stopped and missing permission")

# ---------------------------------------------------------------- cover download
from PIL import Image
png = io.BytesIO(); Image.new("RGB", (64, 64), (10, 200, 30)).save(png, "PNG")
opened = []


class FakeResp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): pass


class FakeOpener:
    def __init__(self, data): self.data = data
    def open(self, req, timeout=None):
        opened.append(req.full_url)
        return FakeResp(self.data)


real_build = m.urllib.request.build_opener
m.urllib.request.build_opener = lambda *h: FakeOpener(png.getvalue())
img = m.fetch_artwork("http://i.scdn.co/image/abc")
assert img.size == (64, 64) and opened[-1].startswith("https://"), opened
for bad in ("https://evil.example/x.png", "file:///etc/passwd", "https://scdn.co.evil.com/x", "ftp://i.scdn.co/x"):
    try:
        m.fetch_artwork(bad)
        raise AssertionError(f"should have rejected {bad}")
    except ValueError:
        pass
m.urllib.request.build_opener = lambda *h: FakeOpener(b"0" * (m.ART_MAX_BYTES + 10))
try:
    m.fetch_artwork("https://i.scdn.co/image/stor")
    raise AssertionError("should have rejected a large image")
except ValueError:
    pass
red = m._SafeRedirect()
try:
    red.redirect_request(None, None, 302, "", {}, "https://evil.example/x")
    raise AssertionError("should have stopped the redirect")
except ValueError:
    pass
ok("cover: https and Spotify hosts only, size limit, no redirects elsewhere")

# ---------------------------------------------------------------- MediaInfo on Mac
m.urllib.request.build_opener = lambda *h: FakeOpener(png.getvalue())
m.time_sleep_real = time.sleep
mi = m.MediaInfo()
assert mi.status == "waiting for Spotify"
th = threading.Thread(target=mi._mac_loop, daemon=True)
orig_sleep = m.time.sleep
m.time.sleep = lambda s: orig_sleep(0.02) if s >= 1.0 else orig_sleep(s)
th.start()
orig_sleep(0.2)
assert mi.title == "Band - Track" and mi.art is not None and mi.status == "ok", (mi.title, mi.status)
scenario["spotify"] = "paused\nBand\nTrack\nhttps://i.scdn.co/image/xyz\n"
orig_sleep(0.1)
assert mi.title == "" and mi.art is not None
m.time.sleep = orig_sleep
ok("MediaInfo fetches track and cover, and shows pause")

# ---------------------------------------------------------------- keyboard and mouse in a real pseudo-terminal
import pty
import termios
master, slave = pty.openpty()
real_stdin, real_stdout = sys.stdin, sys.stdout
sys.stdin = os.fdopen(slave, "r")
sys.stdout = io.StringIO()
before = termios.tcgetattr(slave)
inp = m.Input()
inp.enable()
assert "\x1b[?1000h" in sys.stdout.getvalue()
mid = termios.tcgetattr(slave)
assert not (mid[3] & termios.ICANON) and not (mid[3] & termios.ECHO) and (mid[3] & termios.ISIG)
os.write(master, "m\x1b[<0;12;1M\x1b[<0;12;1mé".encode())
time.sleep(0.05)
ev = inp.poll()
assert ev == [("key", "m"), ("mouse", 0, 11, 0), ("key", "é")], ev
os.write(master, "\x1b[<65;".encode())
time.sleep(0.05)
assert inp.poll() == []
os.write(master, "40;10M".encode())
time.sleep(0.05)
assert inp.poll() == [("mouse", 65, 39, 9)]
inp.disable()
assert termios.tcgetattr(slave) == before, "the terminal was not restored"
assert "\x1b[?1000l" in sys.stdout.getvalue()
sys.stdin, sys.stdout = real_stdin, real_stdout
ok("keys and mouse in the terminal (termios), and the terminal is restored")

# ---------------------------------------------------------------- the whole program, "on a Mac", for 3 seconds
catap.record_system_audio = lambda on_buffer=None, **k: FakeSession(on_buffer, 48000)
scenario["spotify"] = "playing\nBand\nTrack\nhttps://i.scdn.co/image/xyz\n"
master, slave = pty.openpty()
sys.stdin = os.fdopen(slave, "r")
out = io.StringIO()
sys.stdout = out
sys.argv = ["x", "--no-keyboard", "--lang", "en"]
os.environ["COLUMNS"], os.environ["LINES"] = "100", "30"
import _thread
threading.Timer(1.5, lambda: os.write(master, b"t")).start()
threading.Timer(3.0, _thread.interrupt_main).start()
m.main()
sys.stdin, sys.stdout = real_stdin, real_stdout
txt = out.getvalue()
assert "Band" in txt and "theme: neon" in txt and "\x1b[?1049l" in txt, "full screen, track and key press"
ok(f"the whole program ran as on a Mac: {len(txt) // 1024} KB of screen data, track shown, T changed theme")
print("ALL MAC TESTS OK")
