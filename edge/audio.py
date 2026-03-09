"""
Microphone noise level monitor.
Runs in a background thread; exposes current dB SPL reading.
Requires: pyaudio  (sudo apt install python3-pyaudio)
"""

import math
import struct
import threading
import time
from typing import Optional

CHUNK      = 1024
RATE       = 16000
CHANNELS   = 1
MAX_INT16  = 32768.0

_noise_db: Optional[float] = None
_lock      = threading.Lock()
_stop_ev   = threading.Event()
_thread: Optional[threading.Thread] = None


def get_noise_db() -> Optional[float]:
    with _lock:
        return _noise_db


def _find_usb_mic(pa) -> int:
    """Return the PyAudio input device index for the USB webcam mic.
    Falls back to the default input device if none is found."""
    for i in range(pa.get_device_count()):
        info = pa.get_device_info_by_index(i)
        if info.get("maxInputChannels", 0) > 0:
            name = info.get("name", "").lower()
            # Match the USB camera's audio device name
            if "292a" in name or "ar0230" in name or "usb audio" in name:
                return i
    return None   # use PyAudio default


def _loop(stop: threading.Event) -> None:
    global _noise_db
    try:
        import pyaudio
        pa = pyaudio.PyAudio()
        mic_index = _find_usb_mic(pa)
        stream = pa.open(
            format=pyaudio.paInt16,
            channels=CHANNELS,
            rate=RATE,
            input=True,
            input_device_index=mic_index,  # None = system default
            frames_per_buffer=CHUNK,
        )
        while not stop.is_set():
            data    = stream.read(CHUNK, exception_on_overflow=False)
            samples = struct.unpack(f"{CHUNK}h", data)
            rms     = math.sqrt(sum(s * s for s in samples) / CHUNK)
            # Approximate SPL: 0 dBFS ≈ 94 dB SPL for a 1 kHz sine at PA mic
            db = 20 * math.log10(max(rms / MAX_INT16, 1e-9)) + 94
            with _lock:
                _noise_db = round(db, 1)
            time.sleep(0.1)
        stream.stop_stream()
        stream.close()
        pa.terminate()
    except Exception:
        pass   # pyaudio not available or no mic — silently continue


def start() -> None:
    global _thread, _stop_ev
    _stop_ev = threading.Event()
    _thread  = threading.Thread(target=_loop, args=(_stop_ev,), daemon=True, name="audio")
    _thread.start()


def stop() -> None:
    _stop_ev.set()
    if _thread:
        _thread.join(timeout=2)
