"""
Bus Safety Edge Service — FastAPI entry point.

Endpoints:
  GET  /status          — all sensor + camera state as JSON
  GET  /snapshot        — latest annotated JPEG
  GET  /video           — MJPEG stream (use as <img src="..."> in dashboard)
  POST /buzzer/on       — turn buzzer on
  POST /buzzer/off      — turn buzzer off
  POST /buzzer/beep     — fire N short beeps (?duration=0.3&count=2)

Background loop (every TELEMETRY_INTERVAL_S):
  • Writes telemetry row to Supabase
  • Checks danger zone → 3 beeps + critical event (30 s cooldown)
  • Checks gas / noise / temp thresholds → warning events + buzzer

Run:
  sudo /home/ahmed/dhtenv/bin/python -m uvicorn main:app --host 0.0.0.0 --port 8000
"""

import asyncio
import socket
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, Response, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

import audio
import buzzer
import camera
import config
import db
import gsm
import sensors
import stream

# ── Internet connectivity helpers ────────────────────────────

_internet_up: bool        = True   # tracks last known connectivity state
_last_offline_sms: float  = 0.0    # monotonic timestamp of last offline SMS


def _is_internet_up(host: str = "8.8.8.8", port: int = 53, timeout: float = 3.0) -> bool:
    """Quick TCP probe to Google DNS — no HTTP overhead."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _build_offline_sms(s, noise: float | None, cam) -> str:
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lat  = f"{s.gps_lat:.4f}"  if s.gps_lat  is not None else "N/A"
    lon  = f"{s.gps_lon:.4f}"  if s.gps_lon  is not None else "N/A"
    spd  = f"{s.gps_speed_kmh:.0f}" if s.gps_speed_kmh is not None else "N/A"
    temp = f"{s.temp_c:.1f}"   if s.temp_c   is not None else "N/A"
    hum  = f"{s.humidity:.0f}" if s.humidity  is not None else "N/A"
    gas  = f"{s.gas_raw} ({s.gas_quality})" if s.gas_raw is not None else "N/A"
    ndb  = f"{noise:.0f}dB"    if noise       is not None else "N/A"
    danger = f" !DANGER:{cam.danger_class}" if cam.danger else ""
    return (
        f"[{config.BUS_ID}] OFFLINE {ts}\n"
        f"GPS:{lat},{lon} {spd}km/h\n"
        f"Gas:{gas} T:{temp}C Hum:{hum}%\n"
        f"Noise:{ndb}{danger}"
    )[:160]


# ── Event de-duplication ─────────────────────────────────────

_last_event: dict[str, float] = {}
_COOLDOWN = 30.0  # seconds between same-type events


def _can_emit(key: str) -> bool:
    now = time.monotonic()
    if now - _last_event.get(key, 0.0) > _COOLDOWN:
        _last_event[key] = now
        return True
    return False


# ── Background telemetry + alert loop ────────────────────────

async def _telemetry_loop() -> None:
    global _internet_up, _last_offline_sms
    while True:
        await asyncio.sleep(config.TELEMETRY_INTERVAL_S)

        s     = sensors.get_state()
        noise = audio.get_noise_db()
        cam   = camera.get_state()

        # ── Internet / GSM connectivity check ─────────────
        now_mono   = time.monotonic()
        net_online = _is_internet_up()
        if not net_online:
            since_last = now_mono - _last_offline_sms
            if _internet_up or since_last >= config.GSM_SMS_INTERVAL_S:
                # First drop (or periodic reminder) — send SMS
                msg = _build_offline_sms(s, noise, cam)
                # Run blocking serial I/O in a thread to not stall the loop
                await asyncio.get_event_loop().run_in_executor(
                    None, gsm.send_sms, msg
                )
                _last_offline_sms = now_mono
        _internet_up = net_online

        # ── Persist telemetry ─────────────────────────────
        try:
            db.insert_telemetry(
                gas_raw       = s.gas_raw,
                gas_voltage   = s.gas_voltage,
                gas_quality   = s.gas_quality,
                temp_c        = s.temp_c,
                humidity      = s.humidity,
                noise_db      = noise,
                gps_lat       = s.gps_lat,
                gps_lon       = s.gps_lon,
                gps_satellites= s.gps_satellites,
                gps_altitude_m= s.gps_altitude_m,
                gps_speed_kmh = s.gps_speed_kmh,
            )
        except Exception:
            pass

        # ── Danger zone alert ─────────────────────────────
        if cam.danger and _can_emit("danger_zone"):
            snap     = camera.get_snapshot()
            snap_url = None
            if snap:
                ts_str   = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
                snap_url = db.upload_snapshot(snap, f"danger_{ts_str}.jpg")
            try:
                db.insert_event(
                    "danger_zone", "critical",
                    f"Object in door zone: {cam.danger_class}",
                    snap_url,
                )
            except Exception:
                pass
            buzzer.beep(duration=0.3, count=3)

        # ── Gas threshold ────────────────────────────────
        if s.gas_raw is not None and s.gas_raw >= config.GAS_RAW_THRESHOLD and _can_emit("gas_high"):
            try:
                db.insert_event(
                    "gas_high", "warning",
                    f"Gas level high: {s.gas_raw} raw ({s.gas_quality})",
                )
            except Exception:
                pass
            buzzer.beep(duration=0.5, count=2)

        # ── Noise threshold ──────────────────────────────
        if noise is not None and noise >= config.NOISE_DB_THRESHOLD and _can_emit("noise_high"):
            try:
                db.insert_event(
                    "noise_high", "warning",
                    f"Noise level high: {noise:.1f} dB",
                )
            except Exception:
                pass

        # ── Temperature threshold ────────────────────────
        if s.temp_c is not None and s.temp_c >= config.TEMP_C_THRESHOLD and _can_emit("temp_high"):
            try:
                db.insert_event(
                    "temp_high", "warning",
                    f"Temperature high: {s.temp_c:.1f} °C",
                )
            except Exception:
                pass
            buzzer.beep(duration=0.2, count=1)


# ── App lifecycle ─────────────────────────────────────────────

@asynccontextmanager
async def lifespan(_: FastAPI):
    sensors.start()
    audio.start()
    camera.start()
    stream.start()
    await asyncio.get_event_loop().run_in_executor(None, gsm.init)
    task = asyncio.create_task(_telemetry_loop())
    yield
    task.cancel()
    gsm.close()
    stream.stop()
    camera.stop()
    audio.stop()
    sensors.stop()
    buzzer.cleanup()


# ── FastAPI app ───────────────────────────────────────────────

app = FastAPI(title="Bus Safety Edge API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/status", summary="All sensor and camera state")
def status():
    s     = sensors.get_state()
    cam   = camera.get_state()
    noise = audio.get_noise_db()
    return {
        "bus_id": config.BUS_ID,
        "ts":     datetime.now(timezone.utc).isoformat(),
        "gas": {
            "raw":     s.gas_raw,
            "voltage": s.gas_voltage,
            "quality": s.gas_quality,
        },
        "dht": {
            "temp_c":   s.temp_c,
            "humidity": s.humidity,
        },
        "gps": {
            "status":     s.gps_status,
            "lat":        s.gps_lat,
            "lon":        s.gps_lon,
            "satellites": s.gps_satellites,
            "altitude_m": s.gps_altitude_m,
            "speed_kmh":  s.gps_speed_kmh,
        },
        "audio": {"noise_db": noise},
        "camera": {
            "danger":       cam.danger,
            "danger_class": cam.danger_class,
            "detections":   cam.detections,
        },
        "buzzer": {"active": buzzer.is_active()},
    }


@app.get("/snapshot", summary="Latest annotated JPEG frame")
def snapshot():
    data = camera.get_snapshot()
    if data is None:
        return Response(status_code=503, content=b"No snapshot available yet")
    return Response(content=data, media_type="image/jpeg")


@app.get("/video", summary="MJPEG stream — use as <img src=...> in a browser")
async def video():
    async def _gen():
        while True:
            data = camera.get_snapshot()
            if data:
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n"
                    + data
                    + b"\r\n"
                )
            await asyncio.sleep(0.067)  # ~15 fps

    return StreamingResponse(
        _gen(),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@app.get("/stream_url", summary="Cloudflare Stream HLS playback URL for the dashboard")
def stream_url():
    return {"hls_url": config.STREAM_HLS_URL or None}


@app.post("/buzzer/on")
def buzzer_on():
    buzzer.on()
    return {"status": "on"}


@app.post("/buzzer/off")
def buzzer_off():
    buzzer.off()
    return {"status": "off"}


@app.post("/buzzer/beep")
def buzzer_beep(
    duration: float = Query(default=0.3, gt=0, le=5.0),
    count:    int   = Query(default=1,   ge=1, le=10),
):
    buzzer.beep(duration=duration, count=count)
    return {"status": "beeping", "duration": duration, "count": count}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host=config.API_HOST, port=config.API_PORT, reload=False)
