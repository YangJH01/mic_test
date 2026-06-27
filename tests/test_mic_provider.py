# 실제 sounddevice 마이크 입력을 테스트하고, 직접 실행하면 q/exit/Ctrl+C 전까지 계속 읽는다.
# 사용법: uv run python tests/test_mic_provider.py
# unittest: uv run python -B -m unittest tests.test_mic_provider
#
# 출력 예시:
# expected_format=pcm16 bytes=640 sample_rate=16000 channels=1 sample_width=2 frames=320 duration=0.02s
# format=ok audio=receiving rate=50.5/s rms=1300.9 peak=2672
#
# 지표 설명:
# - expected_format: 이 테스트가 기대하는 마이크 chunk 규격이다.
# - format=ok: 지금까지 받은 chunk가 16kHz mono PCM16 20ms 규격을 통과했다는 뜻이다.
# - audio=receiving: 최근 1초 동안 마이크 chunk가 들어왔다는 뜻이다.
# - rate: 최근 1초 동안 읽은 chunk 수다. 20ms chunk이므로 정상은 대략 50/s다.
# - rms/peak: 최근 chunk의 소리 크기다. 말하거나 소리가 들어오면 올라간다.
#
# 정상 기준:
# - format=ok가 계속 출력된다.
# - rate가 첫 1초 이후 대략 50/s 근처로 유지된다.
# - 조용할 때 rms/peak가 낮고, 마이크에 말하면 rms/peak가 눈에 띄게 올라간다.

from __future__ import annotations

import math
import select
import struct
import sys
import time
import unittest
from types import TracebackType


STOP_WORDS = {"q", "quit", "exit"}
SAMPLE_RATE = 16_000
CHANNELS = 1
SAMPLE_WIDTH = 2
FRAME_COUNT = 320
PCM16_20MS_CHUNK_BYTES = SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH * 20 // 1000
TEST_SECONDS = 1.0
MIN_CHUNKS = 5
MIN_RMS = 1.0


class StopInput:
    def __init__(self) -> None:
        self._is_tty = sys.stdin.isatty()
        self._old_terminal_attrs = None
        self._buffer = ""
        self._stdin_closed = False

    def __enter__(self) -> "StopInput":
        if self._is_tty:
            import termios
            import tty

            self._old_terminal_attrs = termios.tcgetattr(sys.stdin)
            tty.setcbreak(sys.stdin)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._is_tty and self._old_terminal_attrs is not None:
            import termios

            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, self._old_terminal_attrs)

    def requested(self) -> bool:
        if self._stdin_closed:
            return False

        ready, _, _ = select.select([sys.stdin], [], [], 0)
        if not ready:
            return False

        if not self._is_tty:
            line = sys.stdin.readline()
            if line == "":
                self._stdin_closed = True
                return False
            return line.strip().lower() in STOP_WORDS

        char = sys.stdin.read(1)
        if char.lower() == "q":
            return True
        if char in {"\n", "\r"}:
            should_stop = self._buffer.strip().lower() in STOP_WORDS
            self._buffer = ""
            return should_stop
        if char.isprintable():
            self._buffer += char
            return self._buffer.strip().lower().endswith("exit")
        return False


def _pcm16_samples(data: bytes) -> tuple[int, ...]:
    return struct.unpack(f"<{len(data) // 2}h", data)


def _rms(chunks) -> float:
    total = 0
    count = 0
    for chunk in chunks:
        for sample in _pcm16_samples(chunk.data):
            total += sample * sample
            count += 1
    return math.sqrt(total / count) if count else 0.0


def _rms_bytes(data: bytes) -> float:
    samples = _pcm16_samples(data)
    if not samples:
        return 0.0
    total = sum(sample * sample for sample in samples)
    return math.sqrt(total / len(samples))


def _peak_bytes(data: bytes) -> int:
    samples = _pcm16_samples(data)
    if not samples:
        return 0
    return max(abs(sample) for sample in samples)


def _assert_expected_chunk_format(chunk) -> None:
    if len(chunk.data) != PCM16_20MS_CHUNK_BYTES:
        raise AssertionError(f"bytes={len(chunk.data)}, expected={PCM16_20MS_CHUNK_BYTES}")
    if chunk.sample_rate != SAMPLE_RATE:
        raise AssertionError(f"sample_rate={chunk.sample_rate}, expected={SAMPLE_RATE}")
    if chunk.channels != CHANNELS:
        raise AssertionError(f"channels={chunk.channels}, expected={CHANNELS}")
    if chunk.sample_width != SAMPLE_WIDTH:
        raise AssertionError(f"sample_width={chunk.sample_width}, expected={SAMPLE_WIDTH}")
    if chunk.frame_count != FRAME_COUNT:
        raise AssertionError(f"frames={chunk.frame_count}, expected={FRAME_COUNT}")
    if chunk.duration_seconds != 0.02:
        raise AssertionError(f"duration={chunk.duration_seconds}, expected=0.02")


def _expected_format_line() -> str:
    return (
        "expected_format=pcm16 "
        f"bytes={PCM16_20MS_CHUNK_BYTES} "
        f"sample_rate={SAMPLE_RATE} "
        f"channels={CHANNELS} "
        f"sample_width={SAMPLE_WIDTH} "
        f"frames={FRAME_COUNT} "
        "duration=0.02s"
    )


class SoundDeviceMicProviderIntegrationTests(unittest.TestCase):
    def _capture_chunks(self) -> list:
        from mic import SoundDeviceMicProvider

        provider = SoundDeviceMicProvider()
        chunks = []
        deadline = time.monotonic() + TEST_SECONDS

        provider.start()
        try:
            while time.monotonic() < deadline:
                chunk = provider.read_chunk(timeout=0.25)
                if chunk is not None:
                    chunks.append(chunk)
        finally:
            provider.stop()

        return chunks

    def test_live_microphone_emits_20ms_pcm16_chunks(self) -> None:
        chunks = self._capture_chunks()

        self.assertGreaterEqual(len(chunks), MIN_CHUNKS)
        for chunk in chunks:
            _assert_expected_chunk_format(chunk)

        self.assertGreater(_rms(chunks), MIN_RMS)


def main() -> int:
    from mic import SoundDeviceMicProvider

    provider = SoundDeviceMicProvider(queue_max_chunks=16)
    total_chunks = 0
    total_bytes = 0
    interval_chunks = 0
    last_report_at = time.monotonic()
    last_rms = 0.0
    last_peak = 0
    format_verified = False

    print("마이크 입력을 계속 읽습니다. 종료: q, exit, Ctrl+C")
    print(_expected_format_line())

    provider.start()
    try:
        with StopInput() as stop_input:
            while True:
                if stop_input.requested():
                    break

                chunk = provider.read_chunk(timeout=0.1)
                now = time.monotonic()
                if chunk is not None:
                    try:
                        _assert_expected_chunk_format(chunk)
                    except AssertionError as exc:
                        print(f"format=bad {exc}")
                        return 1
                    format_verified = True
                    total_chunks += 1
                    total_bytes += len(chunk.data)
                    interval_chunks += 1
                    last_rms = _rms_bytes(chunk.data)
                    last_peak = _peak_bytes(chunk.data)

                if now - last_report_at >= 1.0:
                    chunk_rate = interval_chunks / max(now - last_report_at, 0.001)
                    audio_status = "receiving" if interval_chunks > 0 else "waiting"
                    format_status = "ok" if format_verified else "waiting"
                    print(
                        "format={format_status} audio={audio_status} "
                        "rate={chunk_rate:.1f}/s rms={last_rms:.1f} "
                        "peak={last_peak}".format(
                            format_status=format_status,
                            audio_status=audio_status,
                            chunk_rate=chunk_rate,
                            last_rms=last_rms,
                            last_peak=last_peak,
                        )
                    )
                    interval_chunks = 0
                    last_report_at = now
    except KeyboardInterrupt:
        print("\nCtrl+C로 종료합니다.")
    finally:
        provider.stop()

    print(f"종료됨: total_chunks={total_chunks}, total_bytes={total_bytes}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
