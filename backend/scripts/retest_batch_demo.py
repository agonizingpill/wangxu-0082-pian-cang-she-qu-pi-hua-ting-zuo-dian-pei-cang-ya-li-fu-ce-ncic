"""Run the 24-pad paired 180-degree retest batch end to end.

Usage (from backend/):
    DATABASE_URL=postgresql://wangxu:password@db:5432/wangxu \
    REDIS_URL=redis://redis:6379/0 PROJECT_ID=wangxu-0082 \
    JWT_SECRET=<at least 32 chars> \
    python -m scripts.retest_batch_demo

Prints every pad's orientation-paired conclusion and the wall-clock batch
time; exits non-zero if the 40-second requirement is missed or any item errors.
"""
from core.bootstrap import migrate
from core.db import transaction
from domain import retest
from scripts.seed_demo import demo

LIMIT_MS = 40_000


def main() -> int:
    migrate()
    demo()  # demo accounts, hulls, pads, calibration references and the 24-pad fleet
    with transaction() as conn:
        summary = retest.run_demo_batch(conn, "admin")

    print(f"batch={summary['batch_code']} total={summary['total']} "
          f"pass={summary['pass_count']} fail={summary['fail_count']} "
          f"errors={summary['error_count']} elapsed_ms={summary['elapsed_ms']} "
          f"limit_ms={LIMIT_MS} within_limit={summary['within_limit']}")
    for item in summary["results"]:
        readings = item.get("two_readings") or []
        bias_a = next((r.get("raw_bias_loaded") for r in readings
                       if r.get("orientation") == "A"), None)
        bias_b = next((r.get("raw_bias_loaded") for r in readings
                       if r.get("orientation") == "B"), None)
        print(f"  #{item['index']:02d} {item.get('pad') or item.get('fitting'):<10} "
              f"{item.get('verdict'):<8} raw_loaded_bias A={bias_a} B={bias_b} "
              f"case={item.get('case_code')}")

    if summary["error_count"]:
        print("BATCH HAD ERRORS")
        return 1
    if not summary["within_limit"] or summary["elapsed_ms"] > LIMIT_MS:
        print(f"BATCH EXCEEDED {LIMIT_MS} ms")
        return 1
    print("PAIRED RETEST BATCH OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
