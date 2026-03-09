import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

# ── Supabase ─────────────────────────────────────────────────
SUPABASE_URL: str = os.getenv("SUPABASE_URL", "")
SUPABASE_KEY: str = os.getenv("SUPABASE_KEY", "")
BUS_ID: str = os.getenv("BUS_ID", "")

# ── Arduino / MQ135 ──────────────────────────────────────────
ARDUINO_PORT: str = os.getenv("ARDUINO_PORT", "/dev/ttyACM0")
ARDUINO_BAUD: int = int(os.getenv("ARDUINO_BAUD", "9600"))
VREF: float = float(os.getenv("VREF", "5.0"))
ADC_MAX: int = int(os.getenv("ADC_MAX", "1023"))

# ── GPS ──────────────────────────────────────────────────────
GPS_PORT: str = os.getenv("GPS_PORT", "/dev/serial0")
GPS_BAUD: int = int(os.getenv("GPS_BAUD", "9600"))

# ── DHT11 / Buzzer GPIO ───────────────────────────────────────
DHT_PIN: int = int(os.getenv("DHT_PIN", "18"))
BUZZER_PIN: int = int(os.getenv("BUZZER_PIN", "17"))

# ── Camera ───────────────────────────────────────────────────
CAMERA_INDEX: int = int(os.getenv("CAMERA_INDEX", "0"))

_zone_raw = os.getenv("DANGER_ZONE", "0.0:0.5,0.5:0.5,0.5:1.0,0.0:1.0")
DANGER_ZONE: list[tuple[float, float]] = [
    (float(p.split(":")[0]), float(p.split(":")[1]))
    for p in _zone_raw.split(",")
]
DANGER_FRAMES_THRESHOLD: int = int(os.getenv("DANGER_FRAMES_THRESHOLD", "3"))

# ── Safety thresholds ────────────────────────────────────────
NOISE_DB_THRESHOLD: float = float(os.getenv("NOISE_DB_THRESHOLD", "75.0"))
GAS_RAW_THRESHOLD: int = int(os.getenv("GAS_RAW_THRESHOLD", "400"))
TEMP_C_THRESHOLD: float = float(os.getenv("TEMP_C_THRESHOLD", "45.0"))

# ── Cloudflare Stream ────────────────────────────────────────
# rtmps://live.cloudflare.com:443/live/<stream-key>
STREAM_RTMP_URL: str = os.getenv("STREAM_RTMP_URL", "")
# https://customer-xxx.cloudflarestream.com/<uid>/manifest/video.m3u8
STREAM_HLS_URL: str  = os.getenv("STREAM_HLS_URL", "")

# ── Service ──────────────────────────────────────────────────
TELEMETRY_INTERVAL_S: float = float(os.getenv("TELEMETRY_INTERVAL_S", "5.0"))
API_HOST: str = os.getenv("API_HOST", "0.0.0.0")
API_PORT: int = int(os.getenv("API_PORT", "8000"))
