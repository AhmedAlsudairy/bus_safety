"""
Supabase client helpers.

Functions:
  insert_telemetry(...)  — write one telemetry row
  insert_event(...)      — write one alert/event row
  upload_snapshot(...)   — upload JPEG to Storage, return public URL
"""

from datetime import datetime, timezone
from typing import Optional

from supabase import create_client, Client

import config

_client: Optional[Client] = None


def _get() -> Client:
    global _client
    if _client is None:
        _client = create_client(config.SUPABASE_URL, config.SUPABASE_KEY)
    return _client


def insert_telemetry(
    *,
    gas_raw: Optional[int],
    gas_voltage: Optional[float],
    gas_quality: str,
    temp_c: Optional[float],
    humidity: Optional[float],
    noise_db: Optional[float],
    gps_lat: Optional[float],
    gps_lon: Optional[float],
    gps_satellites: int,
    gps_altitude_m: Optional[float],
    gps_speed_kmh: float,
) -> None:
    if not (config.BUS_ID and config.SUPABASE_URL):
        return
    _get().table("telemetry").insert({
        "bus_id":        config.BUS_ID,
        "ts":            datetime.now(timezone.utc).isoformat(),
        "gas_raw":       gas_raw,
        "gas_voltage":   gas_voltage,
        "gas_quality":   gas_quality,
        "temp_c":        temp_c,
        "humidity":      humidity,
        "noise_db":      noise_db,
        "gps_lat":       gps_lat,
        "gps_lon":       gps_lon,
        "gps_satellites": gps_satellites,
        "gps_altitude_m": gps_altitude_m,
        "gps_speed_kmh": gps_speed_kmh,
    }).execute()


def insert_event(
    event_type: str,
    severity: str,
    message: str,
    snapshot_url: Optional[str] = None,
) -> None:
    if not (config.BUS_ID and config.SUPABASE_URL):
        return
    _get().table("events").insert({
        "bus_id":       config.BUS_ID,
        "ts":           datetime.now(timezone.utc).isoformat(),
        "type":         event_type,
        "severity":     severity,
        "message":      message,
        "snapshot_url": snapshot_url,
    }).execute()


def upload_snapshot(jpeg_bytes: bytes, filename: str) -> Optional[str]:
    """Upload snapshot bytes to the 'snapshots' Supabase Storage bucket.
    Returns a public URL string, or None on failure.
    """
    if not (config.BUS_ID and config.SUPABASE_URL):
        return None
    try:
        path = f"{config.BUS_ID}/{filename}"
        client = _get()
        client.storage.from_("snapshots").upload(
            path,
            jpeg_bytes,
            {"content-type": "image/jpeg", "upsert": "true"},
        )
        return client.storage.from_("snapshots").get_public_url(path)
    except Exception:
        return None
