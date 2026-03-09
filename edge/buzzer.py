"""
Buzzer controller via RPi.GPIO (BCM pin from config).
Supports on/off/beep. Falls back silently if RPi.GPIO is unavailable.
"""

import threading
import time
from typing import Optional

try:
    import RPi.GPIO as GPIO
    _HAS_GPIO = True
except ImportError:
    _HAS_GPIO = False

import config

_lock   = threading.Lock()
_active = False


def _setup() -> None:
    if not _HAS_GPIO:
        return
    GPIO.setmode(GPIO.BCM)
    GPIO.setwarnings(False)
    GPIO.setup(config.BUZZER_PIN, GPIO.OUT, initial=GPIO.LOW)


def on() -> None:
    global _active
    if not _HAS_GPIO:
        return
    with _lock:
        _active = True
        GPIO.output(config.BUZZER_PIN, GPIO.HIGH)


def off() -> None:
    global _active
    if not _HAS_GPIO:
        return
    with _lock:
        _active = False
        GPIO.output(config.BUZZER_PIN, GPIO.LOW)


def beep(duration: float = 0.5, count: int = 1) -> None:
    """Non-blocking beep pattern in a daemon thread."""
    def _do() -> None:
        for _ in range(count):
            on()
            time.sleep(duration)
            off()
            time.sleep(0.1)
    threading.Thread(target=_do, daemon=True).start()


def is_active() -> bool:
    return _active


def cleanup() -> None:
    off()
    if _HAS_GPIO:
        try:
            GPIO.cleanup(config.BUZZER_PIN)
        except Exception:
            pass


_setup()
