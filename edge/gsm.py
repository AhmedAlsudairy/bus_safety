"""
GSM SMS module — sends AT-command SMS over USB-to-TTL serial.

Compatible with SIM800L / SIM900 / SIM7600 and most Hayes-AT modems
wired via USB-to-TTL adapter (RX/TX crossed).

Public API:
  init()              — open serial port, verify modem
  send_sms(msg)       — send SMS to config.GSM_ALERT_NUMBER
  close()             — release serial port
"""

import logging
import threading
import time
from typing import Optional

import serial

import config

log = logging.getLogger(__name__)

_port: Optional[serial.Serial] = None
_lock = threading.Lock()


# ── Lifecycle ─────────────────────────────────────────────────

def init() -> bool:
    """Open the GSM serial port and confirm modem is alive.
    Returns True on success; False if the port can't be opened
    (so the rest of the app still starts normally).
    """
    global _port
    try:
        _port = serial.Serial(
            config.GSM_PORT,
            config.GSM_BAUD,
            timeout=3,
        )
        time.sleep(1.0)               # let modem settle after open
        _port.reset_input_buffer()
        _at("AT")                     # basic liveness ping
        _at("ATE0")                   # disable echo
        _at("AT+CMGF=1")             # set SMS text mode (persist)
        log.info("GSM modem ready on %s @ %d baud", config.GSM_PORT, config.GSM_BAUD)
        return True
    except Exception as exc:
        log.warning("GSM init failed (%s) — SMS alerts disabled", exc)
        _port = None
        return False


def close() -> None:
    global _port
    with _lock:
        if _port and _port.is_open:
            try:
                _port.close()
            except Exception:
                pass
        _port = None


# ── Public send ───────────────────────────────────────────────

def send_sms(message: str) -> bool:
    """Send *message* as plain-text SMS to config.GSM_ALERT_NUMBER.

    The message is automatically truncated to 160 characters so it
    fits in a single SMS PDU.  Returns True on success.
    """
    phone = config.GSM_ALERT_NUMBER
    message = message[:160]

    with _lock:
        if _port is None or not _port.is_open:
            log.warning("GSM: port not open — cannot send SMS to %s", phone)
            return False
        try:
            _at("AT+CMGF=1")                     # ensure text mode
            _at(f'AT+CMGS="{phone}"', wait_for=">", timeout=5.0)
            # body + Ctrl-Z triggers transmission
            _port.write((message + "\x1a").encode())
            # wait up to 15 s for +CMGS: <ref> confirmation
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                line = _port.readline().decode(errors="replace").strip()
                if "+CMGS" in line:
                    log.info("SMS sent to %s", phone)
                    return True
                if "ERROR" in line:
                    log.warning("GSM SMS error response: %s", line)
                    return False
            log.warning("GSM SMS timed out waiting for +CMGS confirmation")
            return False
        except Exception as exc:
            log.warning("GSM send_sms exception: %s", exc)
            return False


# ── Internal helpers ──────────────────────────────────────────

def _at(cmd: str, wait_for: str = "OK", timeout: float = 3.0) -> str:
    """Write an AT command and collect the response."""
    _port.write((cmd + "\r\n").encode())
    deadline = time.monotonic() + timeout
    resp = ""
    while time.monotonic() < deadline:
        line = _port.readline().decode(errors="replace")
        resp += line
        stripped = line.strip()
        if stripped and (wait_for in stripped or "ERROR" in stripped):
            break
    return resp
