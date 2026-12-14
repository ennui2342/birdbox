"""ffmpeg readers. Each runs in a thread and records when it last produced data, so the
main loop can fail loud on a stall."""
import subprocess
import threading
import time
from collections import deque

import numpy as np


def _ffmpeg(args):
    return subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-rtsp_transport", "tcp", *args],
                            stdout=subprocess.PIPE)


class Reader(threading.Thread):
    def __init__(self, name):
        super().__init__(name=name, daemon=True)
        self.last = time.time()
        self.error = None

    def run(self):
        try:
            self.loop()
            self.error = "stream ended"
        except Exception as e:  # surfaced by the main loop's stall check
            self.error = repr(e)


class LowRes(Reader):
    """640x360 BGR frames at FPS, handed to a callback."""
    def __init__(self, url, w, h, fps, on_frame):
        super().__init__("lowres")
        self.args = ["-i", url, "-an", "-vf", f"fps={fps},scale={w}:{h}",
                     "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
        self.shape, self.on_frame = (h, w, 3), on_frame

    def loop(self):
        p = _ffmpeg(self.args)
        n = self.shape[0] * self.shape[1] * 3
        while len(buf := p.stdout.read(n)) == n:
            self.last = time.time()
            self.on_frame(self.last, np.frombuffer(buf, np.uint8).reshape(self.shape))


class Keyframes(Reader):
    """Decodes only the 1080p stream's keyframes (~every 2 s: cheap on a Pi) as JPEGs and
    keeps a rolling buffer, so stills from before an episode are still available."""
    # 5 min: visit stills are saved when an episode ENDS, from this buffer, so it must span the
    # whole episode. At 40 s a 66 s visit (2026-12-14, a bird inside) lost its first 39 s,
    # the arrival included. ~150 KB a keyframe every ~2.2 s: ~20 MB.
    def __init__(self, url, keep_seconds=300):
        super().__init__("keyframes")
        self.args = ["-fflags", "nobuffer", "-skip_frame", "nokey", "-i", url, "-an", "-vsync", "0",
                     "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "3", "-"]
        self.buf, self.keep, self.lock = deque(), keep_seconds, threading.Lock()

    def loop(self):
        p, data = _ffmpeg(self.args), b""
        # read1, not read: read(n) blocks until n bytes arrive, so the tail of each JPEG
        # would wait for the next keyframe's data (seconds of lag, found in testing).
        while chunk := p.stdout.read1(65536):
            data += chunk
            while (end := data.find(b"\xff\xd9")) != -1:
                jpg, data = data[:end + 2], data[end + 2:]
                start = jpg.find(b"\xff\xd8")
                if start == -1:
                    continue
                self.last = time.time()
                with self.lock:
                    self.buf.append((self.last, jpg[start:]))
                    while self.buf and self.buf[0][0] < self.last - self.keep:
                        self.buf.popleft()

    def between(self, t0, t1):
        with self.lock:
            return [(t, j) for t, j in self.buf if t0 <= t <= t1]

    def latest(self):
        with self.lock:
            return self.buf[-1] if self.buf else None


class Audio(Reader):
    """Continuous audio: hourly Opus files on disk, plus per-second loudness (dBFS) to a
    callback from a raw 8 kHz copy."""
    def __init__(self, url, outdir, on_second):
        super().__init__("audio")
        self.args = ["-i", url, "-vn",
                     "-map", "0:a", "-c:a", "libopus", "-b:a", "16k", "-f", "segment",
                     "-segment_time", "3600", "-segment_atclocktime", "1", "-reset_timestamps", "1",
                     "-strftime", "1", f"{outdir}/%Y%m%d-%H%M%S.opus",
                     "-map", "0:a", "-f", "s16le", "-ac", "1", "-ar", "8000", "-"]
        self.outdir, self.on_second = outdir, on_second

    def loop(self):
        p = _ffmpeg(self.args)
        while len(buf := p.stdout.read(16000)) == 16000:   # one second of 8 kHz s16
            self.last = time.time()
            x = np.frombuffer(buf, np.int16).astype(np.float32) / 32768
            rms = float(np.sqrt(np.mean(x * x)))
            self.on_second(self.last, 20 * np.log10(max(rms, 1e-6)))
