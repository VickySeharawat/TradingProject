from __future__ import annotations

from dataclasses import asdict
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.nse_research_pipeline import refresh_nse_research_pipeline


if __name__ == "__main__":
    print(json.dumps(asdict(refresh_nse_research_pipeline()), sort_keys=True))
