# 공통 오디오 상수와 20ms PCM16 오디오 chunk 데이터 모델을 정의한다.

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_SAMPLE_RATE = 16_000
DEFAULT_CHANNELS = 1
PCM16_SAMPLE_WIDTH = 2
DEFAULT_CHUNK_DURATION_MS = 20
PCM16_20MS_CHUNK_BYTES = (
    DEFAULT_SAMPLE_RATE
    * DEFAULT_CHANNELS
    * PCM16_SAMPLE_WIDTH
    * DEFAULT_CHUNK_DURATION_MS
    // 1000
)


@dataclass(frozen=True, slots=True)
class AudioChunk:
    data: bytes
    sequence: int
    timestamp: float
    sample_rate: int = DEFAULT_SAMPLE_RATE
    channels: int = DEFAULT_CHANNELS
    sample_width: int = PCM16_SAMPLE_WIDTH

    @property
    def frame_count(self) -> int:
        return len(self.data) // (self.channels * self.sample_width)

    @property
    def duration_seconds(self) -> float:
        return self.frame_count / self.sample_rate
