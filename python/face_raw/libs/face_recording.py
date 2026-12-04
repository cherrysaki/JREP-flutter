"""Lossless numeric face/iris snapshots, streamed one JSON object per line."""

import json
import math
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path


def json_value(value):
    """Keep protobuf field presence and all populated fields, including extensions."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if hasattr(value, "ListFields"):
        return {field.name: json_value(item) for field, item in value.ListFields()}
    if hasattr(value, "_fields"):
        # MediaPipe Solutions returns a namedtuple *class* with populated class
        # attributes in some versions, rather than a namedtuple instance.
        return {name: json_value(getattr(value, name)) for name in value._fields}
    if isinstance(value, dict):
        return {str(key): json_value(item) for key, item in value.items()}
    if hasattr(value, "tolist"):
        return json_value(value.tolist())
    if hasattr(value, "item"):
        return json_value(value.item())
    return [json_value(item) for item in value]


class FaceRawRecorder:
    def __init__(self, directory, subject_id, metadata):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        self.session_id = uuid.uuid4().hex
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        self.path = directory / ("face_raw_" + stamp + "_" + self.session_id + ".jsonl")
        self.started = time.monotonic()
        self.last_flush = self.started
        self.frame_count = 0
        self.file = self.path.open("x", encoding="utf-8")
        try:
            self._write({"type": "session", "schema_version": 1,
                         "session_id": self.session_id, "subject_id": subject_id,
                         "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                         "metadata": metadata})
            self.file.flush()
        except Exception:
            self.file.close()
            raise

    def _write(self, record):
        # json.dumps preserves Python float precision; never round coordinates.
        line = json.dumps(json_value(record), ensure_ascii=False,
                          allow_nan=False, separators=(",", ":"))
        self.file.write(line + "\n")

    def write_frame(self, timestamp, frame_shape, data, elapsed_sec=None):
        if self.file.closed:
            raise ValueError("Face recording is closed")
        self._write({"type": "frame", "session_id": self.session_id,
                     "frame_index": self.frame_count,
                     "timestamp_unix_sec": timestamp,
                     "timestamp_utc": datetime.fromtimestamp(timestamp, timezone.utc).isoformat(),
                     "elapsed_sec": (time.monotonic() - self.started
                                     if elapsed_sec is None else elapsed_sec),
                     "image_width": frame_shape[1] if frame_shape else None,
                     "image_height": frame_shape[0] if frame_shape else None,
                     "data": data})
        self.frame_count += 1
        if time.monotonic() - self.last_flush >= 1.0:
            self.file.flush()
            self.last_flush = time.monotonic()

    def close(self):
        if not self.file.closed:
            try:
                self._write({"type": "session_end", "session_id": self.session_id,
                             "frame_count": self.frame_count,
                             "timestamp_utc": datetime.now(timezone.utc).isoformat()})
            finally:
                self.file.close()
