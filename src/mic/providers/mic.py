# sounddevice로 Ubuntu/PC 마이크 입력을 받아 AudioChunk로 내보내는 provider다.

from __future__ import annotations

import queue
import threading
import time

import sounddevice as sd

from mic.audio import (
    AudioChunk,
    DEFAULT_CHANNELS,
    DEFAULT_CHUNK_DURATION_MS,
    DEFAULT_SAMPLE_RATE,
    PCM16_SAMPLE_WIDTH,
)


class SoundDeviceMicProvider:
    def __init__(
        self,
        *,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        channels: int = DEFAULT_CHANNELS,
        chunk_duration_ms: int = DEFAULT_CHUNK_DURATION_MS,
        device: int | str | None = None,
        queue_max_chunks: int = 8,
    ) -> None:
        self.sample_rate = sample_rate
        self.channels = channels
        self.chunk_duration_ms = chunk_duration_ms
        self.device = device
        self.queue_max_chunks = queue_max_chunks
        self.blocksize = sample_rate * chunk_duration_ms // 1000
        self._queue: queue.Queue[AudioChunk] = queue.Queue(maxsize=queue_max_chunks)
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._sequence = 0

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_stream, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=1)
            self._thread = None

    def read_chunk(self, timeout: float | None = None) -> AudioChunk | None:
        try:
            return self._queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def _run_stream(self) -> None:
        with sd.RawInputStream(
            samplerate=self.sample_rate,
            channels=self.channels,
            dtype="int16",
            blocksize=self.blocksize,
            device=self.device,
            callback=self._callback,
        ):
            while not self._stop_event.wait(0.05):
                pass

    def _callback(self, indata, frames, time_info, status) -> None:
        del frames, status
        timestamp = float(getattr(time_info, "inputBufferAdcTime", time.monotonic()))
        chunk = AudioChunk(
            data=bytes(indata),
            sequence=self._sequence,
            timestamp=timestamp,
            sample_rate=self.sample_rate,
            channels=self.channels,
            sample_width=PCM16_SAMPLE_WIDTH,
        )
        self._sequence += 1
        try:
            self._queue.put_nowait(chunk)
        except queue.Full:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                pass
            self._queue.put_nowait(chunk)
