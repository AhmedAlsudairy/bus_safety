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
CAMERA_WIDTH: int = int(os.getenv("CAMERA_WIDTH", "640"))
CAMERA_HEIGHT: int = int(os.getenv("CAMERA_HEIGHT", "480"))
CAMERA_FPS: int = int(os.getenv("CAMERA_FPS", "20"))
CAMERA_BUFFER_SIZE: int = int(os.getenv("CAMERA_BUFFER_SIZE", "1"))
CAMERA_JPEG_QUALITY: int = int(os.getenv("CAMERA_JPEG_QUALITY", "72"))
DETECTION_EVERY_N_FRAMES: int = int(os.getenv("DETECTION_EVERY_N_FRAMES", "1"))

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
STREAM_FPS: int = int(os.getenv("STREAM_FPS", str(CAMERA_FPS)))
STREAM_VIDEO_BITRATE: str = os.getenv("STREAM_VIDEO_BITRATE", "700k")
STREAM_MAXRATE: str = os.getenv("STREAM_MAXRATE", "800k")
STREAM_BUFSIZE: str = os.getenv("STREAM_BUFSIZE", "1200k")

# ── GSM / SMS ────────────────────────────────────────────────
GSM_PORT: str         = os.getenv("GSM_PORT", "/dev/ttyUSB0")
GSM_BAUD: int         = int(os.getenv("GSM_BAUD", "9600"))
GSM_ALERT_NUMBER: str = os.getenv("GSM_ALERT_NUMBER", "+96895656005")
# Re-send offline SMS at most every this many seconds while still disconnected
GSM_SMS_INTERVAL_S: float = float(os.getenv("GSM_SMS_INTERVAL_S", "300.0"))

# ── Service ──────────────────────────────────────────────────
TELEMETRY_INTERVAL_S: float = float(os.getenv("TELEMETRY_INTERVAL_S", "5.0"))
API_HOST: str = os.getenv("API_HOST", "0.0.0.0")
API_PORT: int = int(os.getenv("API_PORT", "8000"))
