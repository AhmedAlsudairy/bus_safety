"""
Live Stream Pusher — Mux via RTMP.

Pipes annotated JPEG frames from the camera module into ffmpeg via stdin,
so only ONE process opens /dev/video0. ffmpeg receives frames over a pipe
rather than opening the V4L2 device itself.

How to get your Mux credentials (free tier — 1,000 min/month):
  1. Sign up at dashboard.mux.com (free, no credit card for dev tier)
  2. Video → Live Streams → Create Live Stream
  3. Copy the Stream Key  →  STREAM_RTMP_URL = rtmps://global-live.mux.com:443/app/<stream-key>
  4. Copy the Playback ID →  STREAM_HLS_URL  = https://stream.mux.com/<playback-id>.m3u8
  5. Set both in edge/.env and NEXT_PUBLIC_STREAM_HLS_URL in dashboard/.env.local

Restart the edge service after setting the env vars.
"""

import subprocess
import threading
import time
import logging

import config
import camera  # shared frame source — avoids opening /dev/video0 twice

logger = logging.getLogger("stream")

_proc: subprocess.Popen | None = None
_thread: threading.Thread | None = None
_stop_ev = threading.Event()


def _build_ffmpeg_cmd() -> list[str]:
    return [
        "ffmpeg", "-y",
        "-hide_banner", "-loglevel", "warning",
        # Read JPEG frames from stdin pipe (camera module owns /dev/video0)
        "-f", "mjpeg",
        "-framerate", "15",
        "-i", "pipe:0",
        # Silent audio source — Mux requires an audio track for full compatibility
        "-f", "lavfi",
        "-i", "anullsrc=r=44100:cl=stereo",
        # H.264 video — ultrafast is best for Pi's limited CPU
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-tune", "zerolatency",
        "-b:v", "600k",
        "-maxrate", "700k",
        "-bufsize", "1200k",
        "-pix_fmt", "yuv420p",
        # Keyframe every 2 s at 15 fps — required for Mux low-latency mode
        "-g", "30",
        "-keyint_min", "30",
        # AAC silent audio
        "-c:a", "aac",
        "-b:a", "64k",
        "-ar", "44100",
        # Stop when video ends (keeps audio/video in sync)
        "-shortest",
        # RTMP output → rtmps://global-live.mux.com:443/app/<stream-key>
        "-f", "flv",
        config.STREAM_RTMP_URL,
    ]


def _push_loop(stop: threading.Event) -> None:
    global _proc
    while not stop.is_set():
        logger.info("Starting ffmpeg stream → %s", config.STREAM_RTMP_URL)
        try:
            cmd = _build_ffmpeg_cmd()
            _proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            # Feed JPEG frames from camera module into ffmpeg stdin
            while not stop.is_set() and _proc.poll() is None:
                frame = camera.get_snapshot()
                if frame:
                    try:
                        _proc.stdin.write(frame)
                        _proc.stdin.flush()
                    except BrokenPipeError:
                        break
                time.sleep(1 / 15)  # 15 fps

            if _proc.stdin:
                _proc.stdin.close()
            _, stderr_out = _proc.communicate(timeout=3)
            if stderr_out:
                logger.warning("ffmpeg stderr: %s", stderr_out[-500:].decode(errors="replace"))
        except FileNotFoundError:
            logger.error("ffmpeg not found. Install with: sudo apt install -y ffmpeg")
            return
        except Exception as exc:
            logger.warning("Stream push error: %s", exc)

        if not stop.is_set():
            logger.info("Stream disconnected — reconnecting in 5 s …")
            time.sleep(5)

    logger.info("Stream pusher stopped.")


def start() -> None:
    """Start background RTMP push thread. No-op if STREAM_RTMP_URL is not set."""
    global _thread, _stop_ev
    if not config.STREAM_RTMP_URL:
        logger.info("Streaming disabled: STREAM_RTMP_URL not configured in .env")
        return
    _stop_ev = threading.Event()
    _thread = threading.Thread(
        target=_push_loop, args=(_stop_ev,), daemon=True, name="stream"
    )
    _thread.start()
    logger.info("Stream thread started.")


def stop() -> None:
    """Gracefully stop the RTMP push thread and terminate ffmpeg."""
    _stop_ev.set()
    if _proc and _proc.poll() is None:
        if _proc.stdin:
            try:
                _proc.stdin.close()
            except Exception:
                pass
        _proc.terminate()
        try:
            _proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            _proc.kill()
    if _thread and _thread.is_alive():
        _thread.join(timeout=4)
