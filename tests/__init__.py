# unittest가 로컬 패키지를 import할 수 있도록 src/를 sys.path에 추가한다.
# 사용법: uv run python -B -m unittest discover tests

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
