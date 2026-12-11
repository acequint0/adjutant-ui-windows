#!/usr/bin/env python3
import importlib.util
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("adjutant_server", ROOT / "server.py")
mod = importlib.util.module_from_spec(spec)
sys.modules["adjutant_server"] = mod
spec.loader.exec_module(mod)

LIVE = {
    "config": {
        "currentPeriod": {
            "type": "USAGE_PERIOD_TYPE_WEEKLY",
            "start": "2026-10-21T22:47:06.793+00:00",
            "end": "2026-10-28T22:47:06.793+00:00",
        },
        "creditUsagePercent": 4.0,
        "productUsage": [{"product": "GrokBuild", "usagePercent": 4.0}],
        "isUnifiedBillingUser": True,
        "prepaidBalance": {"val": 98},
    }
}


def test_interpret_credits_remaining():
    parsed = mod.interpret_credits(LIVE)
    assert parsed["ok"] is True
    assert parsed["usedPercent"] == 4.0
    assert parsed["remainingPercent"] == 96.0
    assert parsed["grokBuildPercent"] == 4.0
    assert parsed["prepaidCents"] == 98
    assert parsed["periodEnd"].startswith("2026-10-28")


def test_interpret_credits_rejects_missing_percent():
    parsed = mod.interpret_credits({"config": {"currentPeriod": {"type": "USAGE_PERIOD_TYPE_WEEKLY"}}})
    assert parsed["ok"] is False
    assert "percent" in parsed["error"]


def test_period_token_usage_counts_turns_inside_the_window():
    start = datetime(2026, 10, 21, 22, 47, 6, tzinfo=timezone.utc)
    end = datetime(2026, 10, 28, 22, 47, 6, tzinfo=timezone.utc)
    usage = {
        "turns": [
            {
                "endedAt": "2026-10-20T12:00:00+00:00",
                "inputTokens": 1000,
                "outputTokens": 10,
                "totalTokens": 1010,
            },
            {
                "endedAt": "2026-10-22T01:00:00+00:00",
                "inputTokens": 200,
                "outputTokens": 20,
                "totalTokens": 220,
            },
            {
                "endedAt": "2026-10-22T02:00:00+00:00",
                "inputTokens": 50,
                "outputTokens": 5,
                "totalTokens": 55,
            },
        ]
    }
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        session = root / "cwd" / "sess"
        session.mkdir(parents=True)
        (session / "usage.json").write_text(json.dumps(usage), encoding="utf-8")
        (root / "cwd" / "empty").mkdir()
        (root / "cwd" / "empty" / "usage.json").write_text("{", encoding="utf-8")
        counted = mod.period_token_usage(root, start, end)
    assert counted == {"input": 250, "output": 25, "total": 275, "sessions": 1}


if __name__ == "__main__":
    for fn in [
        test_interpret_credits_remaining,
        test_interpret_credits_rejects_missing_percent,
        test_period_token_usage_counts_turns_inside_the_window,
    ]:
        fn()
        print("ok", fn.__name__)
    print("all passed")
