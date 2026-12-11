"""
Strike 7 Music Visualizer
=========================
Makes the RGB lighting of the Svive Strike 7 keyboard follow whatever your computer
is playing (Spotify, YouTube, anything), and shows a full-screen visualizer in the
terminal: spectrum with falling peaks, stereo VU meter, BPM, the current track,
the album cover as background and the colour the keyboard has right now.

Works on Windows and macOS. The keyboard must be connected with a USB cable.

Windows (Python 3.11+):   start.bat
    py -m pip install hidapi pyaudiowpatch numpy pillow
    py -m pip install winrt-runtime winrt-Windows.Media.Control winrt-Windows.Storage.Streams winrt-Windows.Foundation
Mac (Python 3.11+):       bash start.command
    pip install hidapi numpy pillow sounddevice certifi catap
    (catap records system audio on macOS 14.2+. Older macOS: BlackHole, see README.)

Usage (on Mac: python3 instead of py):
    py strike7_visualizer.py                      # default: mode "pulse", theme "rainbow"
    py strike7_visualizer.py --mode spin          # rotating rainbow, speed follows the music
    py strike7_visualizer.py --mode rain          # raindrops, speed follows the music
    py strike7_visualizer.py --theme neon         # rainbow | neon | fire | matrix | keyboard
    py strike7_visualizer.py --sensitivity 1.5    # more movement
    py strike7_visualizer.py --simple             # a single line instead of full screen
    py strike7_visualizer.py --demo               # built-in demo track instead of system audio
    py strike7_visualizer.py --no-keyboard        # visualizer only
    py strike7_visualizer.py --audio-device NAME  # record from a specific device (e.g. BlackHole)
    py strike7_visualizer.py --lang nb            # screen language: auto | en | nb
    py strike7_visualizer.py --test               # check that the keyboard responds (no sound)

Click "mode", "theme", "background" or the BPM to change them (right-click goes backwards),
and scroll over the spectrum to change the sensitivity. The same with keys:
    M = mode, T = theme, B = background, H / D = half / double BPM, + / - = sensitivity
Missing sound or cover:  py strike7_visualizer.py --diagnose
Ctrl+C quits and restores the lighting.
Nothing is saved to the keyboard: unplug the cable and everything is as before.
"""

import argparse
import asyncio
import codecs
import colorsys
import ctypes
import io
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from collections import deque
from functools import lru_cache

import numpy as np

IS_WINDOWS = os.name == "nt"
IS_MAC = sys.platform == "darwin"

# ================================================================ Language
# The program speaks English. Text shown on screen is also available in Norwegian
# (Bokmål), chosen automatically from the system language or with --lang.

LANG = "en"

NB = {
    " STRIKE 7 ▸ VISUALIZER ": " STRIKE 7 ▸ MUSIKKLYS ",
    "mode: {name} ▾": "modus: {name} ▾",
    "theme: {name} ▾": "tema: {name} ▾",
    "background: {name} ▾": "bakgrunn: {name} ▾",
    "mode: {name}": "modus: {name}",
    "theme: {name}": "tema: {name}",
    "background: {name}": "bakgrunn: {name}",
    "sensitivity: {sens:.2f}": "følsomhet: {sens:.2f}",
    "BPM doubled: {bpm:.0f}": "BPM doblet: {bpm:.0f}",
    "BPM halved: {bpm:.0f}": "BPM halvert: {bpm:.0f}",
    "paused": "pause",
    "listening to: {source}": "lytter på: {source}",
    "demo track (124 BPM)": "demolåt (124 BPM)",
    "system audio (Core Audio)": "systemlyd (Core Audio)",
    "  low level: turn up the volume in Windows": "  lavt nivå: skru opp volumet i Windows",
    "  no or low sound: check the volume and the system audio recording permission":
        "  ingen/lav lyd: sjekk volumet og tillatelsen til systemlydopptak",
    "  low level": "  lavt nivå",
    "   keyboard ": "   tastatur ",
    " {hex}  light {level:3d}": " {hex}  lys {level:3d}",
    "not connected": "ikke tilkoblet",
    "   keys: M T B H D + −": "   taster: M T B H D + −",
    "  no cover: {status}": "  ingen cover: {status}",
    "keyboard not found: visualizer only": "fant ikke tastaturet: bare visualisering",
    "keyboard disconnected": "tastaturet ble koblet fra",
    "treble": "diskant",
    "Connected to {name} (PID {pid:#06x}, VIA protocol {ver})": "Koblet til {name} (PID {pid:#06x}, VIA-protokoll {ver})",
    "Keyboard not found. Showing the visualizer only (restart to use the keyboard).":
        "Fant ikke tastaturet. Viser bare visualiseringen (start på nytt for å bruke tastaturet).",
    "Listening to: {source}  |  mode: {mode}  |  Ctrl+C to stop": "Lytter på: {source}  |  modus: {mode}  |  Ctrl+C for å stoppe",
    "Restoring the lighting …": "Setter lyset tilbake …",
    "Test: the keyboard should change colour for 6 seconds.": "Test: tastaturet skal skifte farge i 6 sekunder.",
    "Done. If you saw the rainbow, everything works.": "Ferdig. Så du regnbuen, virker alt.",
    "starting": "starter",
    "waiting for Spotify": "venter på Spotify",
    "only supported on Windows and Mac": "støttes bare på Windows og Mac",
    "packages missing ({err})": "pakker mangler ({err})",
    "media control failed ({err})": "mediestyring feilet ({err})",
    "Spotify is not playing": "Spotify spiller ikke",
    "could not fetch the cover ({err})": "klarte ikke hente cover ({err})",
    "this app does not send a cover (only Spotify does)": "appen sender ikke cover (bare Spotify gjør det)",
    "error ({err})": "feil ({err})",
    "no app is playing anything": "ingen app spiller noe",
    "the app has not sent a cover yet": "appen har ikke sendt cover ennå",
    "could not read the cover ({err})": "klarte ikke lese cover ({err})",
    "the terminal is not allowed to control {app} (Privacy & Security → Automation)":
        "terminalen har ikke lov å styre {app} (Personvern og sikkerhet → Automatisering)",
}


def tr(text, **values):
    """Translate text shown on screen (English is the key), then fill in {values}."""
    if LANG == "nb":
        text = NB.get(text, text)
    return text.format(**values) if values else text


def detect_language():
    """Norwegian if the system language is Norwegian (nb, nn or no), otherwise English."""
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(var, "")
        if value and value not in ("C", "POSIX", "C.UTF-8"):
            return "nb" if value.split(".")[0].split("_")[0].lower() in ("nb", "nn", "no") else "en"
    if IS_WINDOWS:
        try:
            return "nb" if (ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF) == 0x14 else "en"
        except Exception:
            pass
    if IS_MAC:
        try:
            out = subprocess.run(["/usr/bin/defaults", "read", "-g", "AppleLanguages"],
                                 capture_output=True, text=True, timeout=2).stdout
            first = re.search(r"[A-Za-z]{2,3}", out)
            return "nb" if first and first.group(0).lower() in ("nb", "nn", "no") else "en"
        except Exception:
            pass
    return "en"


def set_language(choice="auto"):
    global LANG
    LANG = detect_language() if choice == "auto" else choice

# ================================================================ VIA / HID

VENDOR_ID = 0x342D          # from Svive-Strike_7.json
PRODUCT_ID = 0xE4F6         # from Svive-Strike_7.json
RAW_USAGE_PAGE = 0xFF60     # VIA raw HID interface
RAW_USAGE = 0x61
REPORT_SIZE = 32

CMD_GET_PROTOCOL = 0x01
CMD_SET_VALUE = 0x07        # id_custom_set_value
CMD_GET_VALUE = 0x08        # id_custom_get_value
CH_RGB_MATRIX = 3           # ["id_qmk_rgb_matrix_*", 3, n] in the JSON file
V_BRIGHTNESS, V_EFFECT, V_SPEED, V_COLOR = 1, 2, 3, 4

EFFECT_SOLID = 1
EFFECT_CYCLE_PINWHEEL = 18
EFFECT_RAINDROPS = 23


class Strike7:
    def __init__(self, pid=None):
        import hid  # the "hidapi" package

        candidates = [
            d for d in hid.enumerate(VENDOR_ID, 0)
            if d.get("usage_page") == RAW_USAGE_PAGE and d.get("usage") == RAW_USAGE
            and (pid is None or d.get("product_id") == pid)
        ]
        candidates.sort(key=lambda d: d.get("product_id") != PRODUCT_ID)
        if not candidates:
            found = hid.enumerate(VENDOR_ID, 0)
            msg = ["Could not find the VIA interface of the Strike 7."]
            if found:
                msg.append("Found other Svive interfaces (VIA probably only works over the cable):")
                for d in found:
                    msg.append(f"  PID {d['product_id']:#06x}  usage_page {d['usage_page']:#06x}  {d.get('product_string')}")
            else:
                msg.append("No Svive devices found. Is the keyboard connected with a USB cable and set to wired mode?")
            msg.append("Tip: --no-keyboard runs the visualizer only.")
            raise SystemExit("\n".join(msg))

        info = candidates[0]
        self.dev = hid.device()
        self.dev.open_path(info["path"])
        self.name = info.get("product_string") or "Strike 7"
        self.pid = info["product_id"]
        self._last = {}

    def _send(self, *payload):
        data = bytes(payload).ljust(REPORT_SIZE, b"\x00")
        res = self.dev.write(b"\x00" + data)             # first byte = report ID
        if isinstance(res, int) and res < 0:
            raise OSError("could not write to the keyboard")

    def _query(self, *payload):
        self._send(*payload)
        # The keyboard answers every packet; skip stale replies left in the queue
        for _ in range(20):
            resp = self.dev.read(REPORT_SIZE, 500)
            if not resp:
                return None
            if list(resp[:len(payload)]) == list(payload):
                return list(resp)
        return None

    def protocol_version(self):
        r = self._query(CMD_GET_PROTOCOL)
        return (r[1] << 8 | r[2]) if r else None

    def get(self, value_id, n=1):
        r = self._query(CMD_GET_VALUE, CH_RGB_MATRIX, value_id)
        return r[3:3 + n] if r else None

    def set(self, value_id, *vals, force=False):
        vals = tuple(int(max(0, min(255, v))) for v in vals)
        if not force and self._last.get(value_id) == vals:
            return
        self._last[value_id] = vals
        self._send(CMD_SET_VALUE, CH_RGB_MATRIX, value_id, *vals)

    def snapshot(self):
        return {
            V_BRIGHTNESS: self.get(V_BRIGHTNESS),
            V_EFFECT: self.get(V_EFFECT),
            V_SPEED: self.get(V_SPEED),
            V_COLOR: self.get(V_COLOR, 2),
        }

    def restore(self, snap):
        for vid in (V_EFFECT, V_BRIGHTNESS, V_SPEED, V_COLOR):
            if snap.get(vid):
                self.set(vid, *snap[vid], force=True)
                time.sleep(0.02)

    def close(self):
        try:
            self.dev.close()
        except Exception:
            pass


# ================================================================ Lydanalyse

class Analyzer:
    """Bass/mid/treble (0..1) with automatic gain, plus beat detection. Drives the keyboard."""

    def __init__(self, rate, sensitivity=1.0, n_fft=2048):
        self.n_fft = n_fft
        self.sens = sensitivity
        self.window = np.hanning(n_fft).astype(np.float32)
        freqs = np.fft.rfftfreq(n_fft, 1.0 / rate)
        self.bands = {
            "bass": (freqs >= 30) & (freqs < 150),
            "mid": (freqs >= 150) & (freqs < 2000),
            "high": (freqs >= 2000) & (freqs < 10000),
        }
        self.peak = {k: 1e-6 for k in self.bands}
        self.bass_hist = deque(maxlen=43)
        self.last_beat = 0.0

    def process(self, mono, now):
        spec = np.abs(np.fft.rfft(mono[-self.n_fft:] * self.window))
        self.last_spec = spec
        out = {}
        for name, mask in self.bands.items():
            e = float(np.sqrt(np.mean(spec[mask] ** 2)))
            self.peak[name] = max(e, self.peak[name] * 0.997, 1e-6)
            out[name] = min(1.0, (e / self.peak[name]) * self.sens)
        b = out["bass"]
        avg = (sum(self.bass_hist) / len(self.bass_hist)) if self.bass_hist else b
        self.bass_hist.append(b)
        beat = b > avg * 1.35 and b > 0.45 and (now - self.last_beat) > 0.18
        if beat:
            self.last_beat = now
        out["beat"] = beat
        return out


class Spectrum:
    """Logarithmic spectrum for the screen, with gravity and peak markers."""

    def __init__(self, rate, sensitivity=1.0, n_fft=4096, f_lo=35.0, f_hi=16000.0):
        self.rate, self.n_fft, self.sens = rate, n_fft, sensitivity
        self.f_lo, self.f_hi = f_lo, min(f_hi, rate * 0.45)
        self.window = np.hanning(n_fft).astype(np.float32)
        self.ref = -20.0
        self.n = 0
        self.configure(32)

    def configure(self, n):
        if n == self.n:
            return
        edges = np.geomspace(self.f_lo, self.f_hi, n + 1)
        binw = self.rate / self.n_fft
        self.idx = []
        for lo, hi in zip(edges[:-1], edges[1:]):
            a = int(lo / binw)
            self.idx.append((a, max(a + 1, int(np.ceil(hi / binw)))))
        self.centers = np.sqrt(edges[:-1] * edges[1:])
        self.tilt = 4.5 * np.log2(self.centers / 1000.0)   # +4.5 dB/octave so the treble shows
        self.bars = np.zeros(n)
        self.peaks = np.zeros(n)
        self.peak_t = np.zeros(n)
        self.n = n

    def update(self, mono, now, dt):
        spec = np.abs(np.fft.rfft(mono[-self.n_fft:] * self.window)) / (self.n_fft / 4)
        vals = np.array([spec[a:b].max() for a, b in self.idx])
        db = 20 * np.log10(vals + 1e-9) + self.tilt
        # Automatic gain: follows the strongest band, even when the computer volume is low.
        self.ref = max(float(db.max()), self.ref - 5 * dt, -80.0)
        lo = max(self.ref - 50, -115.0)                   # below -115 dBFS is just noise
        norm = np.clip((db - lo) / (self.ref - lo) * self.sens, 0, 1) ** 1.3
        rising = norm > self.bars
        self.bars = np.where(rising, self.bars + (norm - self.bars) * 0.75,
                             np.maximum(norm, self.bars - 1.4 * dt))
        up = self.bars >= self.peaks
        self.peaks[up] = self.bars[up]
        self.peak_t[up] = now
        falling = ~up & ((now - self.peak_t) > 0.45)
        self.peaks[falling] = np.maximum(self.bars, self.peaks - 0.7 * dt)[falling]


class VUMeter:
    """Stereo level meter in dBFS with VU-like ballistics and peak hold."""
    FLOOR = -60.0

    def __init__(self, rate):
        self.block = int(rate * 0.05)
        self.level = [self.FLOOR, self.FLOOR]
        self.peak = [self.FLOOR, self.FLOOR]
        self.peak_t = [0.0, 0.0]

    def update(self, stereo, now, dt):
        blk = stereo[-self.block:]
        for ch in (0, 1):
            rms = float(np.sqrt(np.mean(blk[:, ch] ** 2)))
            db = max(self.FLOOR, 20 * np.log10(rms + 1e-9) + 3.0)
            tau = 0.06 if db > self.level[ch] else 0.30
            self.level[ch] += (db - self.level[ch]) * (1 - np.exp(-dt / tau))
            if self.level[ch] >= self.peak[ch]:
                self.peak[ch], self.peak_t[ch] = self.level[ch], now
            elif now - self.peak_t[ch] > 1.2:
                self.peak[ch] = max(self.level[ch], self.peak[ch] - 18 * dt)


class TempoTracker:
    """
    Tempo from autocorrelation of the onset curve (spectral flux) over the last 8 seconds.
    Looks for what repeats instead of counting single hits, so double bass drums
    and syncopation do not fool it. Locks onto the tempo: half/double time counts as
    the same tempo, and a completely new tempo must hold for 4 s before it is used.
    """
    FS = 100.0          # the onset curve is resampled evenly at 100 Hz before analysis
    WINDOW = 8.0
    MIN_SPAN = 5.0

    def __init__(self):
        self.bpms = np.arange(75.0, 190.01, 0.25)
        self.prior = np.exp(-0.5 * (np.log2(self.bpms / 120.0) / 0.8) ** 2)  # prefer around 120
        self.reset()

    def reset(self):
        self.prev = None
        self.t, self.v = deque(), deque()
        self.bpm = None
        self.pending, self.pending_since = None, 0.0
        self.next_eval = 0.0

    def onset(self, mag, now):
        logm = np.log1p(mag)
        if self.prev is not None and len(self.prev) == len(logm):
            self.t.append(now)
            self.v.append(float(np.sum(np.maximum(0.0, logm - self.prev))))
        self.prev = logm
        while self.t and now - self.t[0] > self.WINDOW:
            self.t.popleft()
            self.v.popleft()
        if now >= self.next_eval:
            self.next_eval = now + 0.5
            c = self._estimate()
            if c:
                self._accept(c, now)

    def _estimate(self):
        if len(self.t) < 20 or self.t[-1] - self.t[0] < self.MIN_SPAN:
            return None
        t, v = np.asarray(self.t), np.asarray(self.v)
        if v.max() < 1e-3:
            return None                                   # silence
        grid = np.arange(t[0], t[-1], 1.0 / self.FS)
        e = np.interp(grid, t, v)
        k = int(self.FS * 0.4)
        e = np.maximum(0.0, e - np.convolve(e, np.ones(k) / k, mode="same"))
        e -= e.mean()
        n = len(e)
        f = np.fft.rfft(e, 2 * n)
        ac = np.fft.irfft(f * np.conj(f))[:n]
        if ac[0] <= 0:
            return None
        ac /= ac[0]
        lags = 60.0 / self.bpms * self.FS
        idx = np.arange(n)
        # The beat itself + a little of the half and double period, weighted equally, so
        # neither half nor double time gets an advantage; the prior decides the octave.
        score = (np.interp(lags, idx, ac)
                 + 0.25 * np.interp(2 * lags, idx, ac, right=0.0)
                 + 0.25 * np.interp(lags / 2, idx, ac))
        score *= self.prior
        i = int(np.argmax(score))
        return float(self.bpms[i]) if score[i] > 0.05 else None

    def _accept(self, c, now):
        if self.bpm is None:
            self.bpm = c
            return
        for factor in (1.0, 2.0, 0.5):                    # same tempo, possibly half/double time
            if abs(c * factor / self.bpm - 1) < 0.04:
                self.bpm += (c * factor - self.bpm) * 0.25
                self.pending = None
                return
        if self.pending and abs(c / self.pending - 1) < 0.04:
            if now - self.pending_since > 4.0:            # a new tempo that holds
                self.bpm, self.pending = c, None
        else:
            self.pending, self.pending_since = c, now


# ================================================================ Lysmoduser

class PulseMode:
    """Solid colour: brightness follows the bass, the colour drifts and jumps on beats."""
    effect = EFFECT_SOLID

    def __init__(self):
        self.env = 0.0
        self.hue = 0.0

    def frame(self, a, dt):
        target = a["bass"] ** 1.6
        self.env += (target - self.env) * (0.6 if target > self.env else 0.12)
        self.hue = (self.hue + dt / 40.0) % 1.0
        if a["beat"]:
            self.hue = (self.hue + 0.09) % 1.0
        hue = (self.hue + 0.15 * a["high"]) % 1.0
        sat = 255 - 90 * a["high"] ** 2
        bright = 255 if a["beat"] else 25 + 230 * self.env
        return {V_BRIGHTNESS: (bright,), V_COLOR: (hue * 255, sat)}


class SpeedMode:
    """Built-in effect where speed and brightness follow the music."""

    def __init__(self, effect):
        self.effect = effect
        self.energy = 0.0
        self.hue = 0.0

    def frame(self, a, dt):
        e = 0.6 * a["bass"] + 0.3 * a["mid"] + 0.1 * a["high"]
        self.energy += (e - self.energy) * (0.5 if e > self.energy else 0.08)
        self.hue = (self.hue + dt / 30.0 + (0.12 if a["beat"] else 0)) % 1.0
        return {
            V_SPEED: (20 + 235 * self.energy,),
            V_BRIGHTNESS: (60 + 195 * self.energy,),
            V_COLOR: (self.hue * 255, 255),
        }


MODES = {
    "pulse": lambda: PulseMode(),
    "spin": lambda: SpeedMode(EFFECT_CYCLE_PINWHEEL),
    "rain": lambda: SpeedMode(EFFECT_RAINDROPS),
}


# ================================================================ Lydkilder

class LoopbackCapture:
    """Captures what the computer plays (WASAPI loopback), in stereo."""

    def __init__(self):
        import pyaudiowpatch as pyaudio
        self.pa = pyaudio.PyAudio()
        try:
            wasapi = self.pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        except OSError:
            raise SystemExit("WASAPI is not available. This needs Windows (or try --demo).")
        spk = self.pa.get_device_info_by_index(wasapi["defaultOutputDevice"])
        if not spk.get("isLoopbackDevice"):
            for lb in self.pa.get_loopback_device_info_generator():
                if spk["name"] in lb["name"]:
                    spk = lb
                    break
            else:
                raise SystemExit(f"Could not find a loopback device for the speaker \"{spk['name']}\".")
        self.name = spk["name"]
        self.rate = int(spk["defaultSampleRate"])
        self.channels = max(1, int(spk["maxInputChannels"]))
        self.buf = np.zeros((self.rate, 2), dtype=np.float32)
        self.lock = threading.Lock()
        self.last_audio = 0.0

        def cb(in_data, frame_count, time_info, status):
            x = np.frombuffer(in_data, dtype=np.float32).reshape(-1, self.channels)
            x = x[:, :2] if self.channels >= 2 else np.repeat(x, 2, axis=1)
            with self.lock:
                n = len(x)
                self.buf = np.roll(self.buf, -n, axis=0)
                self.buf[-n:] = x
                self.last_audio = time.time()
            return (None, pyaudio.paContinue)

        self.stream = self.pa.open(
            format=pyaudio.paFloat32, channels=self.channels, rate=self.rate,
            input=True, input_device_index=spk["index"],
            frames_per_buffer=512, stream_callback=cb,
        )

    def latest(self, n):
        with self.lock:
            if time.time() - self.last_audio > 0.25:   # WASAPI sends nothing during silence
                return np.zeros((n, 2), dtype=np.float32)
            return self.buf[-n:].copy()

    def close(self):
        try:
            self.stream.stop_stream()
            self.stream.close()
        finally:
            self.pa.terminate()


class DemoCapture:
    """Small synthetic techno track (124 BPM), computed from the clock. For testing without sound."""
    name = "demo track (124 BPM)"
    rate = 48000

    def __init__(self):
        self.t0 = time.time()

    @staticmethod
    def _noise(i):
        return (np.sin(i * 12.9898) * 43758.5453) % 1.0 * 2 - 1

    def render(self, t):
        beat = 60 / 124
        pos = t / beat
        ph = (pos % 1) * beat                         # time since the last beat
        bar = (pos // 4) % 8
        i = np.round(t * self.rate)
        kick = np.sin(2 * np.pi * (45 * ph + 60 * (1 - np.exp(-ph * 30)) / 30)) * np.exp(-ph * 9)
        n = self._noise(i)
        eighth = ((pos * 2) % 1) * beat / 2
        hat = n * np.exp(-eighth * 35) * 0.5 * (bar >= 1)
        two_four = ((pos % 2) >= 1)
        snare = n * np.exp(-ph * 18) * 0.45 * two_four * (bar >= 2)
        roots = np.array([55.0, 55.0, 65.41, 49.0])[(pos // 8 % 4).astype(int)]
        bass = np.sin(2 * np.pi * roots * t) * np.clip(np.sin(np.pi * ((pos * 2) % 1)), 0, 1) * 0.35 * (bar >= 1)
        arp_notes = np.array([1, 1.25, 1.5, 2, 1.5, 1.25])
        arp_f = roots * 8 * arp_notes[((pos * 4) // 1 % 6).astype(int)]
        arp = np.sign(np.sin(2 * np.pi * arp_f * t)) * np.exp(-((pos * 4) % 1) * 4) * 0.07 * (bar >= 4)
        pad = sum(np.sin(2 * np.pi * roots * 4 * r * t) for r in (1, 1.2, 1.5)) * 0.05
        pan = 0.5 + 0.4 * np.sin(2 * np.pi * pos / 8)
        mid = kick * 0.8 + snare + bass + pad
        left = mid + hat * 0.8 + arp * (1 - pan) * 2
        right = mid + hat * 1.2 + arp * pan * 2
        return np.stack([left, right], axis=1).astype(np.float32) * 0.6

    def latest(self, n, now=None):
        t_end = (now if now is not None else time.time()) - self.t0
        t = t_end - np.arange(n)[::-1] / self.rate
        return self.render(np.maximum(t, 0))

    def close(self):
        pass



class CaptureUnavailable(Exception):
    """The audio source does not exist on this machine (used to fall back to something else)."""


class RingBuffer:
    """Shared ring buffer for the audio sources: the last second in stereo, thread-safe."""

    def __init__(self, rate):
        self.rate = int(rate)
        self.buf = np.zeros((self.rate, 2), dtype=np.float32)
        self.lock = threading.Lock()
        self.last_audio = 0.0

    def push(self, x):
        x = np.asarray(x, dtype=np.float32)
        if x.ndim == 1:
            x = x[:, None]
        x = x[:, :2] if x.shape[1] >= 2 else np.repeat(x[:, :1], 2, axis=1)
        x = x[-self.rate:]
        with self.lock:
            n = len(x)
            self.buf = np.roll(self.buf, -n, axis=0)
            self.buf[-n:] = x
            self.last_audio = time.time()

    def latest(self, n):
        with self.lock:
            if time.time() - self.last_audio > 0.25:    # no data for a while = silence
                return np.zeros((n, 2), dtype=np.float32)
            return self.buf[-n:].copy()


def pcm_to_float(data, bits, is_float, channels):
    """Raw PCM bytes (interleaved) to a float32 matrix (frames, channels)."""
    if is_float and bits == 32:
        x = np.frombuffer(data, dtype=np.float32)
    elif is_float and bits == 64:
        x = np.frombuffer(data, dtype=np.float64).astype(np.float32)
    elif bits == 16:
        x = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
    elif bits == 32:
        x = np.frombuffer(data, dtype=np.int32).astype(np.float32) / 2147483648.0
    elif bits == 24:
        b = np.frombuffer(data, dtype=np.uint8)
        b = b[: len(b) // 3 * 3].reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        x = (np.where(v >= 1 << 23, v - (1 << 24), v)).astype(np.float32) / 8388608.0
    else:
        raise ValueError(f"unknown audio format: {bits} bit")
    ch = max(1, int(channels))
    return x[: len(x) // ch * ch].reshape(-1, ch)


class MacTapCapture:
    """
    Mac: records system audio with Apple's Core Audio taps (macOS 14.2+) via the catap package.
    The first time, macOS asks for permission to record system audio for the terminal.
    """
    name = "system audio (Core Audio)"

    def __init__(self):
        try:
            from catap import record_system_audio
        except Exception as e:
            raise CaptureUnavailable(f"the catap package is missing or not working: {type(e).__name__}: {e}")
        self.ring = None
        self._ready = threading.Event()

        def on_buffer(buffer):
            fmt = buffer.format
            try:
                x = pcm_to_float(buffer.data, fmt.bits_per_sample, fmt.is_float, fmt.num_channels)
            except ValueError:
                return
            if self.ring is None:
                self.ring = RingBuffer(int(fmt.sample_rate) or 48000)
            self.ring.push(x)
            self._ready.set()

        try:
            self.session = record_system_audio(on_buffer=on_buffer)
            self.session.start()
        except Exception as e:
            raise CaptureUnavailable(f"{type(e).__name__}: {e}")
        if not self._ready.wait(5.0):                   # no audio yet: assume 48 kHz
            self.ring = self.ring or RingBuffer(48000)
        self.rate = self.ring.rate

    def latest(self, n):
        return self.ring.latest(n)

    def close(self):
        try:
            self.session.stop()
        except Exception:
            pass


class InputDeviceCapture:
    """
    Records from a named audio device (via sounddevice). Used on Mac with BlackHole
    (older macOS), or on any system with --audio-device.
    """

    def __init__(self, name_hint):
        try:
            import sounddevice as sd
        except Exception as e:
            raise SystemExit(f"The sounddevice package is missing ({e}). Install it with: pip install sounddevice")
        devices = sd.query_devices()
        inputs = [(i, d) for i, d in enumerate(devices) if d.get("max_input_channels", 0) > 0]
        match = next(((i, d) for i, d in inputs if name_hint.lower() in d["name"].lower()), None)
        if match is None:
            lines = [f"No audio device named \"{name_hint}\". Devices you can record from:"]
            lines += [f"  - {d['name']}" for _, d in inputs] or ["  (none)"]
            if name_hint.lower() == "blackhole":
                lines += ["", "On a Mac without Core Audio capture (older than macOS 14.2):",
                          "  1. Install BlackHole:  brew install blackhole-2ch",
                          "  2. Open Audio MIDI Setup and create a Multi-Output Device with your speakers + BlackHole",
                          "  3. Select it as the sound output, then start again."]
            raise SystemExit("\n".join(lines))
        idx, dev = match
        self.name = dev["name"]
        self.rate = int(dev.get("default_samplerate") or 48000)
        self.ring = RingBuffer(self.rate)
        channels = min(2, int(dev["max_input_channels"]))

        def cb(indata, frames, time_info, status):
            self.ring.push(indata)

        self.stream = sd.InputStream(device=idx, channels=channels, samplerate=self.rate,
                                     dtype="float32", blocksize=512, callback=cb)
        self.stream.start()

    def latest(self, n):
        return self.ring.latest(n)

    def close(self):
        try:
            self.stream.stop()
            self.stream.close()
        except Exception:
            pass


def make_capture(args):
    """Pick the audio source based on platform and options."""
    if args.demo:
        return DemoCapture()
    if args.audio_device:
        return InputDeviceCapture(args.audio_device)
    if IS_WINDOWS:
        return LoopbackCapture()
    if IS_MAC:
        try:
            return MacTapCapture()
        except CaptureUnavailable as e:
            print(f"System audio via Core Audio does not work here ({e}).")
            print("Trying the \"BlackHole\" audio device instead …")
            return InputDeviceCapture("BlackHole")
    raise SystemExit("Choose an audio source with --audio-device NAME (e.g. a \"monitor\" source), or try --demo.")


# ================================================================ Track and album cover

def spotify_title():
    """Fallback: reads the Spotify window title ("Artist - Track")."""
    if os.name != "nt":
        return None
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    kernel32.OpenProcess.restype = wintypes.HANDLE
    titles, cache = [], {}

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        length = user32.GetWindowTextLengthW(hwnd)
        if not length:
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in cache:
            name = ""
            h = kernel32.OpenProcess(0x1000, False, pid.value)
            if h:
                buf = ctypes.create_unicode_buffer(520)
                size = wintypes.DWORD(520)
                if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                    name = buf.value.lower()
                kernel32.CloseHandle(h)
            cache[pid.value] = name.endswith("spotify.exe")
        if cache[pid.value]:
            t = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, t, length + 1)
            titles.append(t.value)
        return True

    user32.EnumWindows(cb, 0)
    for t in titles:
        if " - " in t:
            return t
    return "" if titles else None


def trim_borders(img):
    """Remove black borders that some apps put around the cover."""
    try:
        bbox = img.convert("L").point(lambda v: 255 if v > 12 else 0).getbbox()
        if bbox and (bbox[2] - bbox[0]) > img.width * 0.4 and (bbox[3] - bbox[1]) > img.height * 0.4:
            return img.crop(bbox)
    except Exception:
        pass
    return img


def load_winrt():
    """Returns (Manager, Buffer, InputStreamOptions) or raises ImportError explaining why."""
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
    from winrt.windows.storage.streams import Buffer, InputStreamOptions
    from PIL import Image  # noqa: F401
    return Manager, Buffer, InputStreamOptions


def init_com():
    try:
        from winrt.runtime import MTA, init_apartment
        init_apartment(MTA)
    except Exception:
        pass


async def read_thumbnail(ref, Buffer, InputStreamOptions):
    """Read the cover image from media control. Errors are passed on to the caller."""
    from PIL import Image
    stream = await ref.open_read_async()
    size = int(stream.size)
    if size <= 0:
        raise ValueError("the cover image is empty (0 bytes)")
    buf = Buffer(size)
    result = await stream.read_async(buf, size, InputStreamOptions.READ_AHEAD)
    data = bytes(memoryview(result))
    img = Image.open(io.BytesIO(data))
    img.load()
    return trim_borders(img.convert("RGB"))


def pick_session(mgr):
    sessions = list(mgr.get_sessions())
    sess = next((s for s in sessions if "spotify" in (s.source_app_user_model_id or "").lower()), None)
    return sess or mgr.get_current_session()


# ---------------------------------------------------------------- Mac: Spotify / Music via AppleScript

MAC_PLAYER_SCRIPT = {
    # Spotify has "artwork url". The script only runs when the app is already running,
    # so Spotify is never launched by itself.
    "Spotify": """tell application "Spotify"
    set s to player state as string
    if s is "stopped" then return "stopped"
    set t to current track
    return s & linefeed & (artist of t) & linefeed & (name of t) & linefeed & (artwork url of t)
end tell""",
    "Music": """tell application "Music"
    set s to player state as string
    if s is "stopped" then return "stopped"
    set t to current track
    return s & linefeed & (artist of t) & linefeed & (name of t) & linefeed & ""
end tell""",
}
ART_HOSTS = ("scdn.co", "spotifycdn.com", "spotify.com")     # covers are only fetched from here
ART_MAX_BYTES = 5_000_000


def mac_app_running(name):
    try:
        return subprocess.run(["/usr/bin/pgrep", "-x", name], capture_output=True, timeout=2).returncode == 0
    except Exception:
        return False


def mac_now_playing():
    """
    Returns (state, "Artist - Track", cover URL, error message).
    tilstand: "playing" | "paused" | "stopped" | "none"
    """
    for app in ("Spotify", "Music"):
        if not mac_app_running(app):
            continue
        r = subprocess.run(["/usr/bin/osascript", "-e", MAC_PLAYER_SCRIPT[app]],
                           capture_output=True, text=True, timeout=4)
        if r.returncode != 0:
            err = r.stderr.strip()
            if "-1743" in err or "not authorized" in err.lower():
                err = tr("the terminal is not allowed to control {app} (Privacy & Security → Automation)", app=app)
            return "none", None, None, err[:120]
        lines = (r.stdout.rstrip("\n").split("\n") + ["", "", "", ""])[:4]
        state, artist, name, url = (v.strip() for v in lines)
        if state == "stopped":
            continue
        title = f"{artist} - {name}" if artist else name
        return state, title, (url or None), None
    return "none", None, None, None


def _host_allowed(url):
    p = urllib.parse.urlsplit(url)
    host = (p.hostname or "").lower()
    return p.scheme in ("http", "https") and any(host == h or host.endswith("." + h) for h in ART_HOSTS)


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _host_allowed(newurl):
            raise ValueError(f"redirect to an unknown address stopped: {urllib.parse.urlsplit(newurl).hostname}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_artwork(url):
    """Download the cover from Spotify's image server (https only, known hosts only, max 5 MB)."""
    import ssl
    from PIL import Image
    url = url.strip()
    if not _host_allowed(url):
        raise ValueError(f"unknown image address: {urllib.parse.urlsplit(url).hostname}")
    p = urllib.parse.urlsplit(url)
    url = urllib.parse.urlunsplit(("https", p.netloc, p.path, p.query, ""))
    try:
        import certifi                                   # python.org Python on Mac often lacks certificates
        ctx = ssl.create_default_context(cafile=certifi.where())
    except Exception:
        ctx = ssl.create_default_context()
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), _SafeRedirect())
    req = urllib.request.Request(url, headers={"User-Agent": "strike7-music-visualizer"})
    with opener.open(req, timeout=5) as r:
        data = r.read(ART_MAX_BYTES + 1)
    if len(data) > ART_MAX_BYTES:
        raise ValueError("the image is too large")
    img = Image.open(io.BytesIO(data))
    img.load()
    return trim_borders(img.convert("RGB"))


class MediaInfo(threading.Thread):
    """
    Windows: track, artist and album cover from Windows media control (the same panel
    shown when you press the volume keys). Spotify is preferred if several apps play.
    Falls back to the Spotify window title if the winrt packages are missing.
    Mac: Spotify (with cover) or the Music app (without cover) via AppleScript.
    title: "Artist - Track" while playing, "" when paused, None if nothing is found.
    status: short explanation shown on screen when there is no cover.
    """

    def __init__(self, demo=False):
        super().__init__(daemon=True)
        self.title, self.art, self.art_id = None, None, 0
        self.status = tr("starting")
        self._mods = None
        self.demo = demo
        if demo:
            self.title, self.art, self.art_id, self.status = "Demo - Strike 7 Overdrive", demo_cover(), 1, "ok"
            return
        if IS_MAC:
            self.status = tr("waiting for Spotify")
            return
        if not IS_WINDOWS:
            self.status = tr("only supported on Windows and Mac")
            return
        try:
            self._mods = load_winrt()
        except Exception as e:
            self.status = tr("packages missing ({err})", err=f"{type(e).__name__}: {e}")[:80]

    def run(self):
        if self.demo:
            return
        if IS_MAC:
            self._mac_loop()
            return
        if self._mods:
            init_com()
            try:
                asyncio.run(self._smtc_loop())
                return
            except Exception as e:
                self.status = tr("media control failed ({err})", err=f"{type(e).__name__}: {e}")[:80]
        while True:
            try:
                self.title = spotify_title()
            except Exception:
                self.title = None
            time.sleep(1.0)

    def _mac_loop(self):
        last_url, tries = object(), 0
        while True:
            try:
                state, title, url, err = mac_now_playing()
                self.title = title if state == "playing" else ("" if state == "paused" else None)
                if err:
                    self.status = err
                elif state == "none":
                    self.status = tr("Spotify is not playing")
                if url != last_url:
                    last_url, tries = url, 0
                    self.art = None
                    self.art_id += 1
                if url and self.art is None and tries < 5:
                    tries += 1
                    try:
                        self.art = fetch_artwork(url)
                        self.art_id += 1
                        self.status = "ok"
                    except Exception as e:
                        self.status = tr("could not fetch the cover ({err})", err=f"{type(e).__name__}: {e}")[:80]
                elif state in ("playing", "paused") and not url and not err:
                    self.status = tr("this app does not send a cover (only Spotify does)")
            except Exception as e:
                self.status = tr("error ({err})", err=f"{type(e).__name__}: {e}")[:80]
            time.sleep(1.0)

    async def _smtc_loop(self):
        Manager, Buffer, ISO = self._mods
        mgr = await Manager.request_async()
        last_key, tries = None, 0
        while True:
            try:
                sess = pick_session(mgr)
                if sess is None:
                    self.title = None
                    self.status = tr("no app is playing anything")
                else:
                    playing = int(sess.get_playback_info().playback_status) == 4   # 4 = playing
                    props = await sess.try_get_media_properties_async()
                    if props is None:
                        self.title = None
                    else:
                        name = f"{props.artist} - {props.title}" if props.artist else (props.title or "")
                        self.title = name if playing and name else ""
                        key = (props.artist, props.title, props.album_title)
                        if key != last_key:
                            last_key, tries = key, 0
                            self.art = None
                            self.art_id += 1
                        # Spotify often sends the cover a little after the title: retry for up to 15 s
                        if self.art is None and tries < 15:
                            tries += 1
                            if props.thumbnail is None:
                                self.status = tr("the app has not sent a cover yet")
                            else:
                                try:
                                    self.art = await read_thumbnail(props.thumbnail, Buffer, ISO)
                                    self.art_id += 1
                                    self.status = "ok"
                                except Exception as e:
                                    self.status = tr("could not read the cover ({err})", err=f"{type(e).__name__}: {e}")[:80]
            except Exception as e:
                self.status = tr("error ({err})", err=f"{type(e).__name__}: {e}")[:80]
            await asyncio.sleep(1.0)


def diagnose_mac():
    """Mac: check packages, audio capture, Spotify and cover."""
    import platform
    print("macOS", platform.mac_ver()[0] or "?", "| Python", sys.version.split()[0])
    for mod in ("numpy", "PIL", "hid", "sounddevice", "certifi", "catap"):
        try:
            m = __import__(mod)
            print(f"  {mod:12s} OK {getattr(m, '__version__', '')}")
        except Exception as e:
            print(f"  {mod:12s} MISSING ({type(e).__name__}: {e})")
    print("Lydopptak:")
    try:
        cap = MacTapCapture()
        time.sleep(2.0)
        peak = float(np.abs(cap.latest(48000)).max())
        cap.close()
        print(f"  Core Audio OK, {cap.rate} Hz, highest level in the last second: {peak:.4f}"
              + ("  (completely silent: play something and check the system audio recording permission)" if peak == 0 else ""))
    except CaptureUnavailable as e:
        print(f"  Core Audio does not work: {e}")
        try:
            import sounddevice as sd
            names = [d["name"] for d in sd.query_devices() if d.get("max_input_channels", 0) > 0]
            print("  Audio devices you can use with --audio-device:", ", ".join(names) or "none")
        except Exception:
            pass
    print("Now playing:")
    state, title, url, err = mac_now_playing()
    print(f"  state: {state} | track: {title!r} | cover URL: {url!r}" + (f" | error: {err}" if err else ""))
    if url:
        try:
            img = fetch_artwork(url)
            path = os.path.abspath("cover_test.png")
            img.save(path)
            print(f"  cover fetched: {img.size[0]}x{img.size[1]}, saved as {path}")
        except Exception as e:
            print(f"  ERROR fetching the cover: {type(e).__name__}: {e}")


def diagnose():
    """Print what Windows media control reports, and save the cover as cover_test.png."""
    if IS_MAC:
        diagnose_mac()
        return
    print("Python", sys.version.split()[0], "on", sys.platform)
    try:
        import PIL
        print("Pillow:", PIL.__version__)
    except Exception as e:
        print("Pillow MISSING:", e)
    try:
        Manager, Buffer, ISO = load_winrt()
        print("winrt: OK")
    except Exception as e:
        print("winrt MISSING:", type(e).__name__, e)
        print("Try:  py -m pip install winrt-runtime winrt-Windows.Media.Control "
              "winrt-Windows.Storage.Streams winrt-Windows.Foundation")
        return
    init_com()

    async def go():
        mgr = await Manager.request_async()
        sessions = list(mgr.get_sessions())
        print(f"Apps in media control: {len(sessions)}")
        for s in sessions:
            st = int(s.get_playback_info().playback_status)
            print(f"  - {s.source_app_user_model_id}  (status {st}, 4 = playing)")
            p = await s.try_get_media_properties_async()
            if p is None:
                print("      no info")
                continue
            print(f"      {p.artist!r} – {p.title!r}  album {p.album_title!r}")
            print(f"      cover sent: {'yes' if p.thumbnail is not None else 'NO'}")
            if p.thumbnail is not None:
                try:
                    img = await read_thumbnail(p.thumbnail, Buffer, ISO)
                    path = os.path.abspath("cover_test.png")
                    img.save(path)
                    print(f"      cover read: {img.size[0]}x{img.size[1]}, saved as {path}")
                except Exception as e:
                    print(f"      ERROR reading the cover: {type(e).__name__}: {e}")
        sel = pick_session(mgr)
        print("Selected app:", sel.source_app_user_model_id if sel else "none")

    asyncio.run(go())


def demo_cover(size=300):
    """Synthetic "synthwave" cover for demo mode."""
    from PIL import Image
    y, x = np.mgrid[0:size, 0:size] / size
    img = np.zeros((size, size, 3))
    sky = np.clip(y / 0.62, 0, 1)[..., None]
    img[:] = (1 - sky) * np.array([40, 10, 90]) + sky * np.array([255, 70, 140])
    sun = ((x - 0.5) ** 2 + (y - 0.45) ** 2) < 0.22 ** 2
    stripes = (y > 0.45) & ((np.floor((y - 0.45) * 40) % 2) == 0)
    sun_col = (1 - y[..., None]) * np.array([255, 230, 90]) + y[..., None] * np.array([255, 90, 60])
    img[sun & ~stripes] = sun_col[sun & ~stripes]
    ground = y > 0.62
    img[ground] = np.array([20, 5, 40])
    gy = (y - 0.62) / 0.38
    grid = ground & ((np.abs(((x - 0.5) / (gy + 0.08) * 6) % 1 - 0.5) < 0.04)
                     | (np.abs((np.sqrt(np.clip(gy, 0, 1)) * 8) % 1 - 0.5) < 0.06))
    img[grid] = np.array([0, 220, 255])
    return Image.fromarray(img.astype(np.uint8))


# ================================================================ Terminalgrafikk

ESC = "\x1b["
RESET = ESC + "0m"
EIGHTHS = " ▁▂▃▄▅▆▇█"
DIM = (70, 72, 90)
GRID = (38, 40, 52)
TEXT = (225, 228, 240)
BG_MODES = ("cover", "blur", "off")


@lru_cache(maxsize=16384)
def fgcode(c):
    return ESC + "39m" if c is None else f"{ESC}38;2;{c[0]};{c[1]};{c[2]}m"


@lru_cache(maxsize=16384)
def bgcode(c):
    return ESC + "49m" if c is None else f"{ESC}48;2;{c[0]};{c[1]};{c[2]}m"


def q(c):
    return tuple(int(max(0, min(255, v))) & 0xFC for v in c)


def lerp(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def stops(t, cols):
    t = min(max(t, 0.0), 1.0) * (len(cols) - 1)
    i = min(int(t), len(cols) - 2)
    return lerp(cols[i], cols[i + 1], t - i)


def hsv(h, s, v):
    return tuple(c * 255 for c in colorsys.hsv_to_rgb(h % 1.0, s, v))


THEMES = ("rainbow", "neon", "fire", "matrix", "keyboard")


def theme_color(theme, xf, yf, kb_hue):
    if theme == "rainbow":
        return hsv(0.80 * xf, 1 - 0.35 * yf ** 3, 0.45 + 0.55 * yf)
    if theme == "neon":
        return stops(yf, [(0, 120, 255), (0, 230, 255), (190, 60, 255), (255, 40, 200)])
    if theme == "fire":
        return stops(yf, [(110, 0, 0), (230, 30, 0), (255, 130, 0), (255, 220, 60), (255, 250, 200)])
    if theme == "matrix":
        return stops(yf, [(0, 70, 20), (0, 170, 50), (40, 255, 90), (200, 255, 210)])
    return hsv(kb_hue, 1 - 0.4 * yf ** 2, 0.4 + 0.6 * yf)


# Control characters (Esc, BEL etc.) and direction marks are stripped from all text before display.
# Track titles come from outside (Spotify, browsers via Windows), and a title with
# escape sequences could otherwise send commands to the terminal, e.g. write to the clipboard.
UNSAFE = {c: None for c in list(range(0x00, 0x20)) + list(range(0x7F, 0xA0))
          + [0x200E, 0x200F, 0x2028, 0x2029] + list(range(0x202A, 0x202F)) + list(range(0x2066, 0x206A))}


def safe_text(s):
    return str(s).translate(UNSAFE)


class Row:
    """One screen line as a list of cells (foreground, background, character)."""

    def __init__(self):
        self.cells = []
        self.hits = []          # (x0, x1, action) for clickable text

    def add(self, s, color=None, bg=None, hit=None):
        s = safe_text(s)
        c = q(color) if color is not None else None
        b = q(bg) if bg is not None else None
        if hit:
            self.hits.append((len(self.cells), len(self.cells) + len(s), hit))
        self.cells.extend((c, b, ch) for ch in s)
        return self

    def pad(self, width):
        if len(self.cells) < width:
            self.cells.extend((None, None, " ") for _ in range(width - len(self.cells)))
        return self


def enable_vt():
    if os.name == "nt":
        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if k.GetConsoleMode(h, ctypes.byref(mode)):
            k.SetConsoleMode(h, mode.value | 0x0004)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def compose_art(img, w_px, h_px, mode):
    """Build the background in half-block pixels: blurred dark fill + optionally a sharp cover in the middle."""
    from PIL import Image, ImageEnhance, ImageFilter
    iw, ih = img.size
    k = 4                                              # blur at 4x resolution, then scale down: smoother
    s = max(w_px * k / iw, h_px * k / ih)
    fill = img.resize((max(1, round(iw * s)), max(1, round(ih * s))), Image.BILINEAR)
    left, top = (fill.width - w_px * k) // 2, (fill.height - h_px * k) // 2
    fill = fill.crop((left, top, left + w_px * k, top + h_px * k))
    fill = fill.filter(ImageFilter.GaussianBlur(max(4, h_px * k / 6)))
    fill = fill.resize((w_px, h_px), Image.BOX)
    fill = ImageEnhance.Brightness(fill).enhance(0.30)
    if mode == "cover":
        side = min(h_px, w_px)
        sharp = ImageEnhance.Brightness(img.resize((side, side), Image.LANCZOS)).enhance(0.55)
        fill.paste(sharp, ((w_px - side) // 2, (h_px - side) // 2))
    return np.asarray(fill, dtype=np.uint8)


class Display:
    LABELS = [(50, "50"), (100, "100"), (200, "200"), (500, "500"),
              (1000, "1k"), (2000, "2k"), (5000, "5k"), (10000, "10k")]
    GAP = 6   # this many unchanged cells may be included in the same write run

    def __init__(self, theme, mode_name, source_name):
        self.theme, self.mode_name, self.source_name = theme, mode_name, source_name
        self.bg_mode = "cover"
        self.size = None
        self.prev = None
        self.fps = 0.0
        self.bytes_per_frame = 0
        self._frames = deque(maxlen=30)
        self._art_key = None
        self._art_cells = None
        self.hits = []          # (y, x0, x1, action)
        self._toast = ("", 0.0)

    def start(self):
        enable_vt()
        sys.stdout.write(ESC + "?1049h" + ESC + "?25l" + ESC + "2J")
        sys.stdout.flush()

    def stop(self):
        sys.stdout.write(RESET + ESC + "?25h" + ESC + "?1049l")
        sys.stdout.flush()

    def cycle_bg(self, step=1):
        self.bg_mode = BG_MODES[(BG_MODES.index(self.bg_mode) + step) % len(BG_MODES)]

    def toast(self, text, seconds=1.8):
        self._toast = (text, time.time() + seconds)

    def hit_at(self, x, y):
        for hy, x0, x1, action in self.hits:
            if hy == y and x0 <= x < x1:
                return action
        return None

    def layout(self, spec, cols, rows):
        W = max(64, cols - 1)
        H = max(22, rows)
        IW = W - 4
        SH = max(4, H - 13)
        n_target = min(64, (IW + 1) // 3)
        bar_w = max(1, (IW + 1) // n_target - 1)
        n = (IW + 1) // (bar_w + 1)
        spec.configure(n)
        return W, IW, SH, bar_w, n

    def art_cells(self, art, art_id, IW, SH):
        if art is None or self.bg_mode == "off":
            return None
        key = (art_id, IW, SH, self.bg_mode)
        if key != self._art_key:
            px = compose_art(art, IW, SH * 2, self.bg_mode).astype(np.int32) & 0xFC
            top, bot = px[0::2], px[1::2]
            avg = ((top + bot) // 2) & 0xFC
            T = [[tuple(map(int, c)) for c in row] for row in top]
            B = [[tuple(map(int, c)) for c in row] for row in bot]
            A = [[tuple(map(int, c)) for c in row] for row in avg]
            self._art_key, self._art_cells = key, (T, B, A)
        return self._art_cells

    # ---------------------------------------------------------------- build the grid

    def grid(self, spec, vu, info, cols, rows):
        W, IW, SH, bar_w, n = self.layout(spec, cols, rows)
        kb_hue, kb_sat, kb_val = info["kb_color"]
        accent = hsv(kb_hue, kb_sat, 1.0)
        border = lerp(accent, (60, 60, 75), 0.55)
        used = n * bar_w + (n - 1)
        off = (IW - used) // 2
        out = []

        self.hits = []

        def framed(build):
            r = Row().add("│ ", border)
            inner = Row()
            build(inner)
            r.cells.extend(inner.cells[:IW])
            r.pad(W - 2).add(" │", border)
            for x0, x1, act in inner.hits:
                self.hits.append((len(out), x0 + 2, min(x1, IW) + 2, act))
            out.append(r.cells)

        # Top
        title = tr(" STRIKE 7 ▸ VISUALIZER ")
        LINK = (150, 156, 190)
        m_txt, t_txt = tr("mode: {name} ▾", name=self.mode_name), tr("theme: {name} ▾", name=self.theme)
        right_len = len(m_txt) + len(t_txt) + 5
        r = Row().add("╭─", border).add(title, accent)
        r.add("─" * max(1, W - 4 - len(title) - right_len), border).add(" ")
        r.add(m_txt, LINK, hit="mode").add(" · ", DIM).add(t_txt, LINK, hit="theme").add(" ").add("─╮", border)
        for x0, x1, act in r.hits:
            self.hits.append((0, x0, x1, act))
        out.append(r.cells[:W])

        # Now playing
        t = info["title"]
        toast = self._toast[0] if time.time() < self._toast[1] else ""

        def now_playing(l):
            if t:
                song = t.replace(" - ", "  –  ", 1)
                room = IW - 4 - (len(toast) + 3 if toast else 0)
                song = song if len(song) <= room else song[: max(0, room - 1)] + "…"
                l.add("♪ ", accent).add(song, TEXT)
            else:
                l.add("♪ ", DIM).add(tr("paused") if t == "" else tr("listening to: {source}", source=tr(self.source_name)), DIM)
            if toast:
                l.pad(IW - len(toast) - 2).add("▸ " + toast, accent)
        framed(now_playing)
        framed(lambda l: None)

        # Spectrum (with the cover behind)
        art = self.art_cells(info.get("art"), info.get("art_id"), IW, SH)
        bars, peaks = spec.bars, spec.peaks
        tops = bars * SH * 8
        peak_rows = np.minimum(SH - 1, (peaks * SH * 8).astype(int) // 8)
        col_bar = [None] * IW            # which bar each column belongs to
        for i in range(n):
            x0 = off + i * (bar_w + 1)
            for x in range(x0, min(IW, x0 + bar_w)):
                col_bar[x] = i
        xfs = [i / max(1, n - 1) for i in range(n)]
        bc, pc = q(border), None
        for r_i in range(SH):
            b = SH - 1 - r_i
            yf = (b + 1) / SH
            colors = {}
            cells = [(bc, None, "│"), (None, None, " ")]
            T = B = A = None
            if art:
                T, B, A = art[0][r_i], art[1][r_i], art[2][r_i]
            for x in range(IW):
                i = col_bar[x]
                if i is not None:
                    fill = tops[i] - b * 8
                    if fill >= 1 or (b == peak_rows[i] and peaks[i] > 0.03):
                        c = colors.get(i)
                        if c is None:
                            c = colors[i] = q(theme_color(self.theme, xfs[i], yf, kb_hue))
                        if fill >= 8:
                            cells.append((c, A[x] if art else None, "█"))
                        elif fill >= 1:
                            cells.append((c, A[x] if art else None, EIGHTHS[int(fill)]))
                        else:
                            pc = q(lerp(c, (255, 255, 255), 0.55))
                            cells.append((pc, A[x] if art else None, "━"))
                        continue
                if art:
                    cells.append((T[x], B[x], "▀"))
                elif b % 4 == 3:
                    cells.append((q(GRID), None, "·"))
                else:
                    cells.append((None, None, " "))
            cells += [(None, None, " "), (bc, None, "│")]
            self.hits.append((len(out), 2, 2 + IW, "spectrum"))
            out.append(cells)

        # Frequency axis
        axis = [" "] * IW
        for f, label in self.LABELS:
            if f < spec.centers[0] or f > spec.centers[-1]:
                continue
            i = int(np.argmin(np.abs(spec.centers - f)))
            x = off + i * (bar_w + 1)
            if x + len(label) <= IW and all(c == " " for c in axis[max(0, x - 1): x + len(label) + 1]):
                axis[x: x + len(label)] = list(label)
        framed(lambda l: l.add("".join(axis), DIM))
        framed(lambda l: None)

        # VU meter
        VW = IW - 14
        fl = VUMeter.FLOOR

        def zone(db):
            return (40, 220, 110) if db < -12 else (250, 200, 40) if db < -3 else (255, 60, 70)

        for ch, name in ((0, "L"), (1, "R")):
            lvl, pk = vu.level[ch], vu.peak[ch]
            lit = (lvl - fl) / -fl * VW
            pkx = min(VW - 1, int((pk - fl) / -fl * VW))

            def build(l, lit=lit, pkx=pkx, lvl=lvl, name=name):
                l.add(f"{name} ", TEXT).add("▕", DIM)
                for j in range(VW):
                    c = zone(fl + -fl * (j + 1) / VW)
                    if j < lit:
                        l.add("▌", c)
                    elif j == pkx and pkx > 0:
                        l.add("▌", lerp(c, (255, 255, 255), 0.5))
                    else:
                        l.add("▌", lerp(c, (0, 0, 0), 0.82))
                l.add("▏", DIM).add(f"{lvl:6.1f} dB", TEXT if lvl > -40 else DIM)
            framed(build)

        scale = [" "] * VW
        for d in (-50, -40, -30, -20, -12, -6, -3, 0):
            x = int((d - fl) / -fl * VW) - 1
            s = str(d)
            x = max(0, min(VW - len(s), x - len(s) // 2))
            scale[x: x + len(s)] = list(s)
        if max(vu.level) > -40:
            self._loud_t = time.time()
        quiet = time.time() - getattr(self, "_loud_t", time.time()) > 3
        hint = ("" if not quiet else tr("  low level: turn up the volume in Windows") if IS_WINDOWS
                else tr("  no or low sound: check the volume and the system audio recording permission") if IS_MAC
                else tr("  low level"))
        framed(lambda l: l.add("   " + "".join(scale), DIM).add(hint, (250, 200, 40)))
        framed(lambda l: None)

        # Status
        def status(l):
            bpm = info["bpm"]
            l.add("♫ ", accent).add(f"{bpm:4.0f} BPM" if bpm else " ––– BPM", TEXT, hit="bpm")
            l.add("   ")
            l.add("◉ BEAT", (255, 255, 255)) if info["since_beat"] < 0.12 else l.add("○ beat", DIM)
            l.add(tr("   keyboard "), DIM)
            if info["kb_connected"]:
                sw = hsv(kb_hue, kb_sat, max(0.25, kb_val))
                hexc = "#%02X%02X%02X" % tuple(int(c) for c in hsv(kb_hue, kb_sat, 1.0))
                l.add("▐████▌", sw).add(tr(" {hex}  light {level:3d}", hex=hexc, level=int(kb_val * 255)), TEXT)
            else:
                l.add(tr("not connected"), DIM)
            l.add(f"   {self.fps:4.1f} fps   ", DIM).add(tr("background: {name} ▾", name=self.bg_mode), (150, 156, 190), hit="background")
            l.add(tr("   keys: M T B H D + −"), DIM)
            if self.bg_mode != "off" and info.get("art") is None and info.get("art_status"):
                l.add(tr("  no cover: {status}", status=info["art_status"]), (250, 200, 40))
        framed(status)

        out.append(Row().add("╰" + "─" * (W - 2) + "╯", border).cells)
        return out

    # ---------------------------------------------------------------- send to the terminal

    def diff(self, grid, full):
        """Build escape sequences for only the cells that changed since the previous frame."""
        parts = []
        prev = None if full else self.prev
        for y, row in enumerate(grid):
            old = prev[y] if prev is not None and y < len(prev) else None
            if old == row:
                continue
            n = len(row)
            if old is None or len(old) != n:
                runs = [(0, n)]
            else:
                runs, c = [], 0
                while c < n:
                    if row[c] == old[c]:
                        c += 1
                        continue
                    start = last = c
                    c += 1
                    while c < n and c - last <= self.GAP:
                        if row[c] != old[c]:
                            last = c
                        c += 1
                    runs.append((start, last + 1))
                    c = last + 1
            for s, e in runs:
                parts.append(f"{ESC}{y + 1};{s + 1}H")
                cf = cb = 0
                for f, b, ch in row[s:e]:
                    if f != cf:
                        parts.append(fgcode(f))
                        cf = f
                    if b != cb:
                        parts.append(bgcode(b))
                        cb = b
                    parts.append(ch)
                parts.append(RESET)
            if old is None or len(old) != n:
                parts.append(ESC + "K")
        if full:
            parts.append(f"{ESC}{len(grid) + 1};1H{ESC}J")
        self.prev = grid
        return "".join(parts)

    def render(self, spec, vu, info):
        cols, rows = shutil.get_terminal_size((100, 30))
        full = (cols, rows) != self.size
        if full:
            self.size = (cols, rows)
            sys.stdout.write(RESET + ESC + "2J")
        now = time.time()
        self._frames.append(now)
        if len(self._frames) > 1:
            self.fps = (len(self._frames) - 1) / (self._frames[-1] - self._frames[0])
        data = self.diff(self.grid(spec, vu, info, cols, rows), full)
        self.bytes_per_frame = len(data)
        sys.stdout.write(data)
        sys.stdout.flush()


# ================================================================ Hovedprogram

def connect_keyboard(pid=None):
    """Try to connect to the keyboard. Returns (kb, snapshot, error message)."""
    try:
        kb = Strike7(pid)
    except SystemExit as e:                               # keyboard not found
        return None, None, str(e)
    except Exception as e:                                # e.g. hidapi missing
        return None, None, f"{type(e).__name__}: {e}"
    try:
        return kb, kb.snapshot(), None
    except Exception as e:
        kb.close()
        return None, None, f"{type(e).__name__}: {e}"


def run_test(kb):
    print(tr("Test: the keyboard should change colour for 6 seconds."))
    kb.set(V_EFFECT, EFFECT_SOLID, force=True)
    kb.set(V_BRIGHTNESS, 255, force=True)
    t0 = time.time()
    while time.time() - t0 < 6:
        kb.set(V_COLOR, ((time.time() - t0) / 3.0) % 1.0 * 255, 255)
        time.sleep(0.03)
    print(tr("Done. If you saw the rainbow, everything works."))


class Input:
    """
    Keyboard and mouse in the terminal window. Turns on mouse tracking (xterm/SGR, supported by
    Windows Terminal, iTerm2 and most modern terminals) and turns input into events:
      ("key", "m")  or  ("mouse", button, x, y)   (x, y from 0, presses only)
    """
    MOUSE_RE = re.compile(r"\x1b\[<(\d+);(\d+);(\d+)([Mm])")
    OTHER_RE = re.compile(r"\x1b\[[\d;?]*[A-Za-z~]")
    PARTIAL_RE = re.compile(r"\x1b(\[[<\d;?]*)?$")

    def __init__(self):
        self.buf = ""
        self._old = None
        self._term = None
        self._dec = codecs.getincrementaldecoder("utf-8")("replace")

    def enable(self):
        if not IS_WINDOWS and sys.stdin.isatty():
            import termios
            import tty
            self._fd = sys.stdin.fileno()
            self._term = termios.tcgetattr(self._fd)
            tty.setcbreak(self._fd)                       # character by character, no echo (Ctrl+C still works)
        if os.name == "nt":
            k = ctypes.windll.kernel32
            self._h = k.GetStdHandle(-10)
            mode = ctypes.c_uint32()
            if k.GetConsoleMode(self._h, ctypes.byref(mode)):
                self._old = mode.value
                # VT input (0x200) + extended flags (0x80), without QuickEdit (0x40), which would grab the mouse
                k.SetConsoleMode(self._h, (mode.value | 0x0200 | 0x0080) & ~0x0040)
        sys.stdout.write(ESC + "?1000h" + ESC + "?1006h")
        sys.stdout.flush()

    def disable(self):
        sys.stdout.write(ESC + "?1000l" + ESC + "?1006l")
        sys.stdout.flush()
        if self._old is not None:
            ctypes.windll.kernel32.SetConsoleMode(self._h, self._old)
        if self._term is not None:
            import termios
            termios.tcsetattr(self._fd, termios.TCSADRAIN, self._term)
            self._term = None

    def poll(self):
        if os.name == "nt":
            import msvcrt
            while msvcrt.kbhit():
                self.buf += msvcrt.getwch()
        elif self._term is not None:
            import select
            while select.select([self._fd], [], [], 0)[0]:
                data = os.read(self._fd, 1024)
                if not data:
                    break
                self.buf += self._dec.decode(data)
        return self.parse()

    def parse(self):
        events, b, i = [], self.buf, 0
        while i < len(b):
            if b[i] == "\x1b":
                m = self.MOUSE_RE.match(b, i)
                if m:
                    if m.group(4) == "M":                  # press (not release)
                        events.append(("mouse", int(m.group(1)), int(m.group(2)) - 1, int(m.group(3)) - 1))
                    i = m.end()
                    continue
                if self.PARTIAL_RE.match(b, i):           # the sequence has not fully arrived yet
                    break
                m = self.OTHER_RE.match(b, i)
                i = m.end() if m else i + 1                # arrow keys etc. are ignored
                continue
            events.append(("key", b[i].lower()))
            i += 1
        self.buf = b[i:]
        return events


class Controls:
    """What can be changed while the program runs, by key or mouse."""
    KEYS = {"m": ("mode", 1), "t": ("theme", 1), "b": ("background", 1), "d": ("bpm", 1), "h": ("bpm", -1),
            "+": ("sensitivity", 1), "=": ("sensitivity", 1), "-": ("sensitivity", -1)}

    def __init__(self, mode_name, disp, kb, tempo, an, spec):
        self.disp, self.kb, self.tempo, self.an, self.spec = disp, kb, tempo, an, spec
        self.mode_name, self.mode = None, None
        self.set_mode(mode_name, announce=False)

    def _toast(self, text):
        if self.disp:
            self.disp.toast(text)

    def set_mode(self, name, announce=True):
        self.mode_name, self.mode = name, MODES[name]()
        if self.kb:
            self.kb.set(V_EFFECT, self.mode.effect, force=True)
        if self.disp:
            self.disp.mode_name = name
        if announce:
            self._toast(tr("mode: {name}", name=name))

    def act(self, action, step=1):
        if action == "mode":
            names = list(MODES)
            self.set_mode(names[(names.index(self.mode_name) + step) % len(names)])
        elif action == "theme" and self.disp:
            self.disp.theme = THEMES[(THEMES.index(self.disp.theme) + step) % len(THEMES)]
            self._toast(tr("theme: {name}", name=self.disp.theme))
        elif action == "background" and self.disp:
            self.disp.cycle_bg(step)
            self._toast(tr("background: {name}", name=self.disp.bg_mode))
        elif action == "bpm" and self.tempo.bpm:
            self.tempo.bpm *= 2.0 if step > 0 else 0.5
            self.tempo.pending = None
            self._toast(tr("BPM doubled: {bpm:.0f}" if step > 0 else "BPM halved: {bpm:.0f}", bpm=self.tempo.bpm))
        elif action == "sensitivity":
            sens = min(4.0, max(0.3, self.spec.sens * (1.15 if step > 0 else 1 / 1.15)))
            self.spec.sens = self.an.sens = sens
            self._toast(tr("sensitivity: {sens:.2f}", sens=sens))

    def handle(self, event):
        if event[0] == "key":
            if event[1] in self.KEYS:
                self.act(*self.KEYS[event[1]])
            return
        _, btn, x, y = event
        action = self.disp.hit_at(x, y) if self.disp else None
        base = btn & ~(4 | 8 | 16)                        # strip Shift/Alt/Ctrl
        if base in (64, 65):                              # scroll wheel
            if action == "spectrum":
                self.act("sensitivity", 1 if base == 64 else -1)
        elif base in (0, 2) and action and action != "spectrum":
            self.act(action, 1 if base == 0 else -1)      # left = forward/double, right = back/halve


def simple_meter(a):
    bar = lambda v: "#" * int(v * 12)
    return f"\r bass {bar(a['bass']):<12} mid {bar(a['mid']):<12} {tr('treble')} {bar(a['high']):<12} {'*' if a['beat'] else ' '} "


def main():
    ap = argparse.ArgumentParser(description="Music visualizer and RGB lighting for the Svive Strike 7")
    ap.add_argument("--mode", choices=MODES.keys(), default="pulse", help="how the keyboard lights up")
    ap.add_argument("--theme", choices=THEMES, default="rainbow", help="colours of the spectrum")
    ap.add_argument("--background", choices=BG_MODES, default="cover", help="album cover behind the spectrum")
    ap.add_argument("--sensitivity", dest="sens", type=float, default=1.0, help="more or less movement (default 1.0)")
    ap.add_argument("--fps", type=int, default=40)
    ap.add_argument("--simple", action="store_true", help="a single line instead of full screen")
    ap.add_argument("--demo", action="store_true", help="built-in demo track instead of system audio")
    ap.add_argument("--no-keyboard", dest="no_kb", action="store_true", help="visualizer only")
    ap.add_argument("--audio-device", default=None, help="record from a specific audio device, e.g. BlackHole")
    ap.add_argument("--test", action="store_true", help="check the keyboard without sound")
    ap.add_argument("--diagnose", action="store_true", help="show what the system reports about audio, track and cover")
    ap.add_argument("--lang", choices=("auto", "en", "nb"), default="auto", help="screen language (default: system language)")
    ap.add_argument("--pid", type=lambda s: int(s, 0), default=None, help=argparse.SUPPRESS)
    args = ap.parse_args()
    set_language(args.lang)

    if args.diagnose:
        diagnose()
        return

    kb, snap = None, None
    want_kb = not args.no_kb
    if args.test:
        kb = Strike7(args.pid)                            # --test should fail clearly if the keyboard is missing
        snap = kb.snapshot()
    elif want_kb:
        kb, snap, _ = connect_keyboard(args.pid)
        if kb:
            ver = kb.protocol_version()
            print(tr("Connected to {name} (PID {pid:#06x}, VIA protocol {ver})", name=kb.name, pid=kb.pid, ver=ver if ver is not None else "?"))
        else:
            print(tr("Keyboard not found. Showing the visualizer only (restart to use the keyboard)."))
    if args.test:
        try:
            run_test(kb)
        finally:
            kb.restore(snap)
            kb.close()
        return

    cap = make_capture(args)
    an = Analyzer(cap.rate, args.sens)
    spec = Spectrum(cap.rate, args.sens)
    vu = VUMeter(cap.rate)
    tempo = TempoTracker()
    last_title = None
    kb_state = {V_COLOR: (0, 255), V_BRIGHTNESS: (128,)}

    media = MediaInfo(demo=args.demo)
    media.start()

    disp = None
    if not args.simple:
        disp = Display(args.theme, args.mode, cap.name)
        disp.bg_mode = args.background
        disp.start()
    else:
        print(tr("Listening to: {source}  |  mode: {mode}  |  Ctrl+C to stop", source=tr(cap.name), mode=args.mode))
    ctl = Controls(args.mode, disp, kb, tempo, an, spec)
    inp = Input()
    if disp:
        inp.enable()
        if want_kb and kb is None:
            disp.toast(tr("keyboard not found: visualizer only"), 5)

    def kb_lost():
        nonlocal kb, snap
        try:
            kb.close()
        except Exception:
            pass
        kb, snap = None, None
        ctl.kb = None
        if disp:
            disp.toast(tr("keyboard disconnected"), 4)

    try:
        period = 1.0 / args.fps
        prev = time.time()
        last_render = 0.0
        while True:
            now = time.time()
            dt, prev = max(1e-3, now - prev), now
            stereo = cap.latest(spec.n_fft)
            mono = stereo.mean(axis=1)
            a = an.process(mono, now)
            if media.title != last_title:                # new track (or pause): restart tempo
                last_title = media.title
                tempo.reset()
            tempo.onset(an.last_spec, now)
            try:
                for event in inp.poll():
                    ctl.handle(event)
            except OSError:
                kb_lost()
            out = ctl.mode.frame(a, dt)
            kb_state.update(out)
            if kb:
                try:
                    for vid, vals in out.items():
                        kb.set(vid, *vals)
                except OSError:
                    kb_lost()
            spec.update(mono, now, dt)
            vu.update(stereo, now, dt)

            if disp and now - last_render >= 0.9 * period:
                last_render = now
                h, s = kb_state[V_COLOR]
                disp.render(spec, vu, {
                    "title": media.title,
                    "art": media.art,
                    "art_id": media.art_id,
                    "art_status": media.status,
                    "bpm": tempo.bpm,
                    "since_beat": now - an.last_beat,
                    "kb_color": (h / 255, s / 255, kb_state[V_BRIGHTNESS][0] / 255),
                    "kb_connected": kb is not None,
                })
            elif not disp:
                sys.stdout.write(simple_meter(a))
                sys.stdout.flush()
            time.sleep(max(0.0, period - (time.time() - now)))
    except KeyboardInterrupt:
        pass
    finally:
        if disp:
            inp.disable()
            disp.stop()
        cap.close()
        if kb:
            print(tr("Restoring the lighting …"))
            try:
                kb.restore(snap)
            except OSError:
                pass
            kb.close()


if __name__ == "__main__":
    main()
