"""
Camera module — MobileNet-SSD person/vehicle detection with a configurable
danger zone polygon drawn near the bus door.

Uses OpenCV DNN backend with MobileNet-SSD (Caffe) — no PyTorch/ultralytics
needed.  Model files (~23 MB) are downloaded automatically on first run to
the same directory as this script.

Runs in a background thread.  Exposes:
  get_state()    → DetectionState (danger flag + detections)
  get_snapshot() → latest annotated JPEG bytes
"""

import threading
import time
import urllib.request
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

import config

# ── Shared raw-frame queue for the stream module ─────────────
# stream.py reads (h, w, bgr_bytes) tuples from here instead of
# opening /dev/video0 a second time (V4L2 only allows one reader).
_frame_queue: deque = deque(maxlen=2)   # keep only the 2 most recent frames
_frame_queue_lock = threading.Lock()


def get_latest_raw_frame():
    """Return the latest (height, width, bgr_bytes) tuple, or None."""
    with _frame_queue_lock:
        return _frame_queue[-1] if _frame_queue else None

# ── MobileNet-SSD COCO class list (21 classes, 0 = background) ──────────────
_ALL_CLASSES = [
    "background", "aeroplane", "bicycle", "bird", "boat",
    "bottle", "bus", "car", "cat", "chair", "cow",
    "diningtable", "dog", "horse", "motorbike", "person",
    "pottedplant", "sheep", "sofa", "train", "tvmonitor",
]

# Indices we care about for bus door safety
DANGER_CLASSES: dict[int, str] = {
    2:  "bicycle",
    6:  "bus",
    7:  "car",
    14: "motorbike",
    15: "person",
}

# Model files — downloaded once next to this script
_MODEL_DIR   = Path(__file__).parent / "models"
_PROTO_PATH  = _MODEL_DIR / "MobileNetSSD_deploy.prototxt"
_MODEL_PATH  = _MODEL_DIR / "MobileNetSSD_deploy.caffemodel"
_PROTO_URL   = (
    "https://raw.githubusercontent.com/chuanqi305/MobileNet-SSD/"
    "master/deploy.prototxt"
)
_MODEL_URL   = (
    "https://github.com/chuanqi305/MobileNet-SSD/raw/master/"
    "mobilenet_iter_73000.caffemodel"
)

CONF_THRESHOLD = 0.45   # minimum detection confidence


def _ensure_model() -> None:
    """Download model files if not already present."""
    _MODEL_DIR.mkdir(parents=True, exist_ok=True)
    for path, url in ((_PROTO_PATH, _PROTO_URL), (_MODEL_PATH, _MODEL_URL)):
        if not path.exists():
            print(f"[camera] Downloading {path.name} …")
            urllib.request.urlretrieve(url, path)
            print(f"[camera] Saved {path.name} ({path.stat().st_size // 1024} KB)")


@dataclass
class DetectionState:
    danger: bool = False
    danger_class: str = ""
    danger_frame_count: int = 0
    detections: list = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)


_state = DetectionState()
_last_jpeg: Optional[bytes] = None
_jpeg_lock = threading.Lock()
_stop_ev   = threading.Event()
_thread: Optional[threading.Thread] = None
_last_det_list: list = []


def get_state() -> DetectionState:
    return _state


def get_snapshot() -> Optional[bytes]:
    with _jpeg_lock:
        return _last_jpeg


# ── Geometry ─────────────────────────────────────────────────

def _in_polygon(px: float, py: float, poly: list[tuple[float, float]]) -> bool:
    n, inside, j = len(poly), False, len(poly) - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def _in_danger_zone(xyxy: list, fw: int, fh: int) -> bool:
    x1, y1, x2, y2 = xyxy
    # Check bottom-center and bottom corners of the bounding box
    pts = [
        ((x1 + x2) / 2 / fw, y2 / fh),
        (x1 / fw, y2 / fh),
        (x2 / fw, y2 / fh),
    ]
    return any(_in_polygon(px, py, config.DANGER_ZONE) for px, py in pts)


def _draw_zone(frame: np.ndarray) -> None:
    h, w = frame.shape[:2]
    pts = np.array(
        [(int(x * w), int(y * h)) for x, y in config.DANGER_ZONE],
        dtype=np.int32,
    )
    overlay = frame.copy()
    cv2.fillPoly(overlay, [pts], (0, 100, 255))
    cv2.addWeighted(overlay, 0.2, frame, 0.8, 0, frame)
    cv2.polylines(frame, [pts], isClosed=True, color=(0, 165, 255), thickness=2)
    cv2.putText(frame, "DOOR ZONE", (pts[0][0] + 4, pts[0][1] + 18),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 165, 255), 1)


# ── Main detection loop ───────────────────────────────────────

def _loop(stop: threading.Event) -> None:
    global _last_jpeg

    _ensure_model()
    net = cv2.dnn.readNetFromCaffe(str(_PROTO_PATH), str(_MODEL_PATH))
    # Use OpenCL if available (helps a little on Pi), otherwise CPU
    net.setPreferableBackend(cv2.dnn.DNN_BACKEND_DEFAULT)
    net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)

    # Use integer index with explicit V4L2 backend
    cap = cv2.VideoCapture(config.CAMERA_INDEX, cv2.CAP_V4L2)
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, config.CAMERA_WIDTH)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config.CAMERA_HEIGHT)
    cap.set(cv2.CAP_PROP_FPS, config.CAMERA_FPS)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, config.CAMERA_BUFFER_SIZE)

    if not cap.isOpened():
        import logging
        logging.getLogger("camera").error(
            "Cannot open /dev/video%d — check it is plugged in and not in use.",
            config.CAMERA_INDEX,
        )
        return

    consecutive = 0
    frame_idx = 0
    detect_every = max(1, config.DETECTION_EVERY_N_FRAMES)
    target_frame_time = 1.0 / max(1, config.CAMERA_FPS)

    while not stop.is_set():
        frame_started = time.monotonic()
        ret, frame = cap.read()
        if not ret:
            time.sleep(0.05)
            continue

        h, w = frame.shape[:2]

        _draw_zone(frame)

        det_list = _last_det_list
        if frame_idx % detect_every == 0:
            # MobileNet-SSD expects 300×300, mean subtraction (127.5, 127.5, 127.5)
            blob = cv2.dnn.blobFromImage(
                cv2.resize(frame, (300, 300)),
                scalefactor=0.007843,
                size=(300, 300),
                mean=127.5,
            )
            net.setInput(blob)
            detections = net.forward()   # shape: (1, 1, 200, 7)

            det_list = []
            for i in range(detections.shape[2]):
                conf_val = float(detections[0, 0, i, 2])
                if conf_val < CONF_THRESHOLD:
                    continue
                cls_id = int(detections[0, 0, i, 1])
                if cls_id not in DANGER_CLASSES:
                    continue

                x1 = int(detections[0, 0, i, 3] * w)
                y1 = int(detections[0, 0, i, 4] * h)
                x2 = int(detections[0, 0, i, 5] * w)
                y2 = int(detections[0, 0, i, 6] * h)
                det_list.append({
                    "class": DANGER_CLASSES[cls_id],
                    "conf": round(conf_val, 2),
                    "bbox": [x1, y1, x2, y2],
                })
            _last_det_list[:] = det_list

        in_zone = False
        zone_class = ""
        for det in det_list:
            x1, y1, x2, y2 = det["bbox"]
            label = det["class"]
            conf_val = float(det["conf"])
            xyxy = [x1, y1, x2, y2]
            hit = _in_danger_zone(xyxy, w, h)
            color = (0, 0, 255) if hit else (0, 255, 0)
            cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
            cv2.putText(frame, f"{label} {conf_val:.0%}",
                        (x1, max(y1 - 5, 10)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)
            if hit:
                in_zone = True
                zone_class = label

        consecutive = consecutive + 1 if in_zone else max(0, consecutive - 1)
        triggered   = consecutive >= config.DANGER_FRAMES_THRESHOLD

        if triggered:
            cv2.rectangle(frame, (0, 0), (w, 50), (0, 0, 200), -1)
            cv2.putText(frame, "!! DANGER — OBJECT IN DOOR ZONE !!",
                        (10, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)

        with _state._lock:
            _state.danger             = triggered
            _state.danger_class       = zone_class if triggered else ""
            _state.danger_frame_count = consecutive
            _state.detections         = det_list[:10]

        _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, config.CAMERA_JPEG_QUALITY])
        with _jpeg_lock:
            _last_jpeg = buf.tobytes()

        # Push raw BGR frame for the stream module
        with _frame_queue_lock:
            _frame_queue.append((h, w, frame.tobytes()))
        frame_idx += 1

        elapsed = time.monotonic() - frame_started
        if elapsed < target_frame_time:
            time.sleep(target_frame_time - elapsed)

    cap.release()


# ── Lifecycle ────────────────────────────────────────────────

def start() -> None:
    global _thread, _stop_ev
    _stop_ev = threading.Event()
    _thread  = threading.Thread(target=_loop, args=(_stop_ev,), daemon=True, name="camera")
    _thread.start()


def stop() -> None:
    _stop_ev.set()
    if _thread:
        _thread.join(timeout=3)
