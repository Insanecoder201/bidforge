"""CI/CD Eval Gate for BidForge.

Usage (from repo root):
  backend/.venv/bin/python eval_suite.py --threshold 0.90
  backend/.venv/bin/python eval_suite.py --category guardrail --trials 3
  backend/.venv/bin/python eval_suite.py --test-case rag_01_hybrid_retrieval_exact
"""

import argparse
import asyncio
import os
from pathlib import Path
import sys

_REPO_ROOT = Path(__file__).resolve().parent
_BACKEND_DIR = _REPO_ROOT / "backend"

# Ensure both `evals` (repo root) and `app` (backend/) are importable
sys.path.insert(0, str(_REPO_ROOT))
sys.path.insert(0, str(_BACKEND_DIR))

# Load .env from repo root and run with backend/ as cwd for relative DB/Chroma paths
from dotenv import load_dotenv

load_dotenv(_REPO_ROOT / ".env")
os.chdir(_BACKEND_DIR)

from evals.harness import BidForgeEvalHarness


def _print_report(report: dict, threshold: float) -> None:
    print(f"\n=== BidForge Eval Run {report['run_id']} (trials={report['n_trials']}) ===")
    print(f"{'ID':<32} {'PASS@1':<8} {'SCORE':<7} {'REASONING'}")
    print("-" * 95)
    for c in report["cases"]:
        status = "PASS" if c["pass_at_1"] else "FAIL"
        print(f"{c['id']:<32} {status:<8} {c['avg_score']:<7.2f} {c['reasoning']}")
    print("-" * 95)
    print(
        f"Total: {report['total_cases']} | "
        f"pass@1: {report['pass_at_1']:.1%} | "
        f"pass^k: {report['pass_pow_k']:.1%} | "
        f"Threshold: {threshold:.1%}"
    )


async def _main(args: argparse.Namespace) -> int:
    harness = BidForgeEvalHarness()
    report = await harness.run_all(
        n_trials=args.trials,
        test_case_id=args.test_case,
        category=args.category,
        save_report=not args.no_save,
    )
    _print_report(report, args.threshold)
    if report["pass_at_1"] < args.threshold:
        print(f"\nCI GATE FAILED: pass@1 ({report['pass_at_1']:.1%}) < {args.threshold:.1%}")
        return 1
    print("\nCI GATE PASSED")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="BidForge AI Eval Suite")
    parser.add_argument("--threshold", type=float, default=0.90, help="Min pass@1 rate (default 0.90)")
    parser.add_argument("--trials", type=int, default=1, help="Trials per case for pass^k (default 1)")
    parser.add_argument("--test-case", type=str, default=None, help="Run a single test case ID")
    parser.add_argument("--category", type=str, default=None, help="Filter by test case category")
    parser.add_argument("--no-save", action="store_true", help="Skip saving JSON/SQLite results")
    parsed_args = parser.parse_args()
    sys.exit(asyncio.run(_main(parsed_args)))
