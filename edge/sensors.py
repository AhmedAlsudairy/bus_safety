"""
Sensor manager: MQ135 (via Arduino serial), DHT11, GPS.
All sensors run in daemon background threads; a shared SensorState
dataclass is updated in-place with a threading.Lock for safety.
"""

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

import serial

try:
    import board
    import adafruit_dht
    _HAS_CIRCUITPYTHON = True
except Exception:
    _HAS_CIRCUITPYTHON = False

import config


# ── Shared state ─────────────────────────────────────────────

@dataclass
class SensorState:
    # MQ135
    gas_raw: Optional[int] = None
    gas_voltage: Optional[float] = None
    gas_quality: str = "Unknown"
    # DHT11
    temp_c: Optional[float] = None
    humidity: Optional[float] = None
    # GPS
    gps_status: str = "NoFix"
    gps_lat: Optional[float] = None
    gps_lon: Optional[float] = None
    gps_satellites: int = 0
    gps_altitude_m: Optional[float] = None
    gps_speed_kmh: float = 0.0
    # Internal
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)


_state = SensorState()


def get_state() -> SensorState:
    return _state


# ── Helpers ──────────────────────────────────────────────────

def _air_quality(raw: int) -> str:
    if raw < 150:
        return "Good"
    if raw < 300:
        return "Moderate"
    if raw < 500:
        return "Unhealthy"
    return "Hazardous"


# ── Arduino / MQ135 loop ─────────────────────────────────────

def _arduino_loop(stop: threading.Event) -> None:
    while not stop.is_set():
        ser: Optional[serial.Serial] = None
        try:
            ser = serial.Serial(config.ARDUINO_PORT, config.ARDUINO_BAUD, timeout=2)
            time.sleep(2)
            ser.reset_input_buffer()
            while not stop.is_set():
                line = ser.readline().decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                raw_v: Optional[int] = None
                volt: Optional[float] = None
                # Format 1: "raw,voltage"
                if "," in line:
                    parts = line.split(",")
                    if len(parts) == 2:
                        try:
                            raw_v = int(parts[0].strip())
                            volt  = float(parts[1].strip())
                        except ValueError:
                            pass
                # Format 2: "sensor = 281"
                if raw_v is None:
                    m = re.search(r"(-?\d+)", line)
                    if m:
                        raw_v = int(m.group(1))
                        volt  = (raw_v / config.ADC_MAX) * config.VREF
                if raw_v is not None:
                    with _state._lock:
                        _state.gas_raw     = raw_v
                        _state.gas_voltage = volt
                        _state.gas_quality = _air_quality(raw_v)
        except Exception:
            time.sleep(3)
        finally:
            if ser:
                try:
                    ser.close()
                except Exception:
                    pass


# ── DHT11 loop ───────────────────────────────────────────────

def _dht_loop(stop: threading.Event) -> None:
    dht_dev = None
    if _HAS_CIRCUITPYTHON:
        try:
            pin = getattr(board, f"D{config.DHT_PIN}", None)
            if pin:
                dht_dev = adafruit_dht.DHT11(pin, use_pulseio=False)
        except Exception:
            dht_dev = None

    while not stop.is_set():
        if dht_dev is not None:
            try:
                t = dht_dev.temperature
                h = dht_dev.humidity
                if isinstance(t, (int, float)) and isinstance(h, (int, float)):
                    with _state._lock:
                        _state.temp_c   = float(t)
                        _state.humidity = float(h)
            except RuntimeError:
                pass  # DHT11 transient read errors are normal
            except Exception:
                pass
        time.sleep(2)


# ── GPS loop ─────────────────────────────────────────────────

def _parse_coord(value: str, hemi: str) -> Optional[float]:
    try:
        dot = value.find(".")
        if dot < 0:
            return None
        deg = int(value[:dot - 2])
        mins = float(value[dot - 2:])
        dec = deg + mins / 60.0
        if hemi in ("S", "W"):
            dec *= -1
        return dec
    except (ValueError, IndexError):
        return None


def _parse_nmea(sentence: str) -> None:
    if not sentence.startswith("$"):
        return
    payload = sentence.split("*")[0]
    parts = payload.split(",")
    if len(parts) < 2:
        return
    t = parts[0]
    if t in ("$GPRMC", "$GNRMC") and len(parts) > 7:
        status = "Fix" if parts[2] == "A" else "NoFix"
        lat = _parse_coord(parts[3], parts[4])
        lon = _parse_coord(parts[5], parts[6])
        try:
            spd = float(parts[7]) * 1.852 if parts[7] else 0.0
        except ValueError:
            spd = 0.0
        with _state._lock:
            _state.gps_status = status
            if lat is not None and lon is not None:
                _state.gps_lat, _state.gps_lon = lat, lon
            _state.gps_speed_kmh = spd
    if t in ("$GPGGA", "$GNGGA") and len(parts) > 9:
        fix_q = parts[6]
        with _state._lock:
            _state.gps_status = "Fix" if fix_q and fix_q != "0" else "NoFix"
            try:
                _state.gps_satellites = int(parts[7]) if parts[7] else 0
            except ValueError:
                pass
            try:
                _state.gps_altitude_m = float(parts[9]) if parts[9] else None
            except ValueError:
                pass


def _gps_loop(stop: threading.Event) -> None:
    gps_ports = [config.GPS_PORT, "/dev/serial0", "/dev/ttyAMA0", "/dev/ttyS0"]
    while not stop.is_set():
        ser: Optional[serial.Serial] = None
        for port in gps_ports:
            try:
                ser = serial.Serial(port, config.GPS_BAUD, timeout=1)
                break
            except serial.SerialException:
                ser = None
        if ser is None:
            time.sleep(5)
            continue
        try:
            while not stop.is_set():
                line = ser.readline().decode("ascii", errors="ignore").strip()
                if line:
                    _parse_nmea(line)
        except Exception:
            time.sleep(2)
        finally:
            try:
                ser.close()
            except Exception:
                pass


# ── Lifecycle ────────────────────────────────────────────────

_stop_event = threading.Event()
_threads: list[threading.Thread] = []


def start() -> None:
    global _stop_event, _threads
    _stop_event = threading.Event()
    _threads = [
        threading.Thread(target=_arduino_loop, args=(_stop_event,), daemon=True, name="arduino"),
        threading.Thread(target=_dht_loop,     args=(_stop_event,), daemon=True, name="dht"),
        threading.Thread(target=_gps_loop,     args=(_stop_event,), daemon=True, name="gps"),
    ]
    for t in _threads:
        t.start()


def stop() -> None:
    _stop_event.set()
    for t in _threads:
        t.join(timeout=2)
