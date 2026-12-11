# Strike 7 Music Visualizer

[![CI](https://github.com/codeplexing/strike7-music-visualizer/actions/workflows/ci.yml/badge.svg)](https://github.com/codeplexing/strike7-music-visualizer/actions/workflows/ci.yml)

A terminal music visualizer for **Windows** and **macOS** that also makes the RGB lighting of the
**Svive Strike 7** keyboard follow the music. It captures whatever your computer is playing
(Spotify, YouTube, anything), shows a live spectrum, a stereo VU meter, BPM and the album cover
right in the terminal, and makes the keyboard pulse to the beat.

![Screenshot in demo mode](docs/screenshot.png)

*Screenshot in demo mode (`--demo`) with the built-in demo track and test cover.*

## Features

- **The keyboard follows the music:** pulses on the bass, changes colour on the beat, or drives
  the speed of the built-in effects.
- **Spectrum** from 35 Hz to 16 kHz, with smooth bars and slowly falling peaks.
- **Stereo VU meter** with peak hold.
- **BPM** from its own tempo analysis (autocorrelation), which is not fooled by double bass drums.
- **Track and album cover**, with the cover as a background behind the spectrum.
- **Clickable:** change mode, theme and background with the mouse, and scroll to adjust sensitivity.
- Captures everything the computer plays, not just Spotify. No logins or API keys.
- Works on the keyboard's stock firmware. Nothing is flashed or saved to the keyboard.

## Getting started

The keyboard must be connected with a **USB cable** (VIA does not work wirelessly).
You need **Python 3.11 or newer**.

### Windows

1. Install Python if you do not have it: `winget install Python.Python.3.13`
2. Double-click `start.bat`, or run `.\start.bat` in Terminal.
3. Play some music.

Looks best in Windows Terminal (included with Windows 11).

### Mac

1. Install Python from [python.org](https://www.python.org/downloads/) or with `brew install python`.
2. Open Terminal in the folder and run `bash start.command`.
   The first run creates a separate Python environment in the folder (`.venv`) and installs the packages.
3. Play some music in Spotify.

The first time, macOS asks for two permissions for your terminal app. Allow both:
- **System audio recording:** to hear the music.
- **Control Spotify (Automation):** to read the track and cover.

If you said no, turn them on in *System Settings → Privacy & Security*.
If the keyboard is not found, try giving the terminal access under *Input Monitoring* in the same place.

**Terminal:** Apple's Terminal supports 24-bit colour from macOS 26 (Tahoe). On older versions,
use [iTerm2](https://iterm2.com) or [Ghostty](https://ghostty.org).

**macOS older than 14.2:** recording system audio then needs the free BlackHole audio driver:
1. `brew install blackhole-2ch`
2. Open *Audio MIDI Setup*, create a *Multi-Output Device* with your speakers and BlackHole,
   and select it as the sound output.
3. Start as usual. The script finds BlackHole by itself.

### Without the keyboard

If the keyboard is not connected at startup, the program runs as a visualizer only
(restart it to use the keyboard). If you unplug the cable while it runs, the visualizer keeps going.
To skip looking for the keyboard entirely: `--no-keyboard`. Without music: `--demo`.

## Usage

| Option | What it does |
|---|---|
| `--mode pulse \| spin \| rain` | How the keyboard lights up |
| `--theme rainbow \| neon \| fire \| matrix \| keyboard` | Colours of the spectrum |
| `--background cover \| blur \| off` | Album cover behind the spectrum |
| `--sensitivity 1.5` | More or less movement |
| `--demo` | Built-in demo track instead of system audio |
| `--no-keyboard` | Visualizer only, without looking for the keyboard |
| `--audio-device NAME` | Record from a specific audio device, e.g. `BlackHole` |
| `--simple` | A single line instead of full screen |
| `--lang auto \| en \| nb` | Screen language (default: your system language) |
| `--test` | Check that the keyboard responds |
| `--diagnose` | Show what the system reports about audio, track and cover |

**While it runs:** click *mode*, *theme*, *background* or the BPM number (right-click goes
backwards), and scroll over the spectrum to change the sensitivity. The same with keys:
`M` mode, `T` theme, `B` background, `H`/`D` half/double BPM, `+`/`-` sensitivity, `Ctrl+C` quit.

The lighting is restored when you quit.

**Language:** the program is in English. The text on screen is also available in Norwegian,
which is picked automatically when your system language is Norwegian, or with `--lang nb`.

## How it works

| | Windows | Mac |
|---|---|---|
| System audio | WASAPI loopback (`pyaudiowpatch`) | Core Audio tap (`catap`, macOS 14.2+), otherwise BlackHole |
| Track and cover | Windows media control (`winrt`), any app | Spotify via AppleScript (Music app: track only) |
| Keys and mouse | Console API + VT mouse tracking | `termios` + VT mouse tracking |
| Keyboard | VIA over raw HID (`hidapi`) | Same |

- **Keyboard:** the Strike 7 is a VIA/QMK keyboard. The script speaks the VIA protocol over
  raw HID (`usage page 0xFF60`) and only sets lighting values (effect, brightness, speed and
  colour on channel 3). The IDs come from Svive's VIA file for the keyboard.
- **Audio:** an FFT splits the sound into bands, and a beat detector finds the drum hits.
- **Tempo:** autocorrelation of spectral flux over the last 8 seconds, locked against
  half/double time so the number does not jump.
- **Graphics:** 24-bit colour and half-block characters in the terminal. Only the characters
  that change are sent, about 6 KB per frame at 40 frames per second.

## Other keyboards

Other VIA keyboards with RGB Matrix should work if you change `VENDOR_ID` and `PRODUCT_ID`
at the top of `strike7_visualizer.py` (you find them in the keyboard's VIA file), and check
that the lighting channel is the same.

## Security

- **Audio:** analysed in memory and never saved.
- **Keyboard:** only receives lighting values, never saving, keymap or firmware commands.
- **Text:** track titles are stripped of control characters before display, so a malicious
  title cannot send commands to the terminal.
- **Network:** the Windows version does not use the network. The Mac version downloads the
  album cover from Spotify's image server, because Spotify only provides a link. The download is
  limited to https, Spotify's hosts and 5 MB, and redirects to other hosts are blocked.

## Tests

```
python tests/test_offline.py         # VIA packets and lighting modes with a fake keyboard
python tests/test_tempo.py           # BPM on synthetic tracks, including double bass drums
python tests/test_interactive.py     # mouse, keys, click areas and screen language
python tests/test_render.py          # screen drawing through a terminal emulator
python tests/test_mac.py             # the Mac parts with faked catap, osascript and terminal (Mac/Linux)
python tests/test_keyboard_auto.py   # no keyboard at startup, and the cable pulled out while running
```

### Automatically on GitHub

On every push, and once a week, GitHub Actions runs (`.github/workflows/ci.yml`):

- **Tests:** all the tests above, on Python 3.11 and 3.13.
- **Security:** [pip-audit](https://github.com/pypa/pip-audit) checks the packages for known
  vulnerabilities on Windows, Mac and Linux, and [bandit](https://github.com/PyCQA/bandit) looks for
  dangerous patterns in the code. Only medium and high severity findings fail the build. The
  low-severity ones have been reviewed: `try/except: pass` is used on purpose where an error must
  not stop the visualizer, and `subprocess` only starts fixed Mac programs by their full path.

[Dependabot](.github/dependabot.yml) suggests updates when the packages get new versions.
Tools do not catch everything: the control-character issue in track titles was found by asking
"which data comes from outside?", not by a scanner.

## Related projects

This project stands on the shoulders of others. If one of these suits you better, use it:

- **[cava](https://github.com/karlstav/cava)**: the classic terminal music visualizer, mature, fast
  and very configurable. If you only want a visualizer, cava is a great choice. This project is
  first and foremost about driving the keyboard, with the visualizer as a bonus.
- **[OpenRGB](https://gitlab.com/CalcProgrammer1/OpenRGB)** and
  **[Keyboard Visualizer](https://github.com/CalcProgrammer1/KeyboardVisualizer)**: RGB control across
  brands, with music visualization on the lights themselves.
- **[SignalRGB](https://docs.signalrgb.com/qmk)**: per-key effects on QMK keyboards, but requires
  flashing custom firmware.
- **[RGB_Music_Sync](https://github.com/Barraggann/RGB_Music_Sync)**: makes RGB lighting follow Apple
  Music on Windows, via OpenRGB and VIA keyboards.
- **[qmk_hid](https://github.com/FrameworkComputer/qmk_hid)**: command-line tool for controlling
  QMK/VIA keyboards over raw HID.

## Thanks to

- [QMK](https://docs.qmk.fm) and [VIA](https://caniusevia.com), which make it possible to control the
  keyboard without flashing anything.
- [hidapi](https://github.com/trezor/cython-hidapi), [NumPy](https://numpy.org) and
  [Pillow](https://python-pillow.org).
- [PyAudioWPatch](https://github.com/s0d3s/PyAudioWPatch) and [PyWinRT](https://github.com/pywinrt/pywinrt)
  for audio and media control on Windows.
- [catap](https://github.com/sbetko/catap) and [python-sounddevice](https://github.com/spatialaudio/python-sounddevice)
  for audio on Mac.
- Svive, for publishing the VIA file for the Strike 7.

## License

MIT. See [LICENSE](LICENSE).

Made as a hobby project, with help from Claude (Anthropic).
