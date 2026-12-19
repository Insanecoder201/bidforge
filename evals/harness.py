"""Eval Harness runner — executes test_cases.json, computes pass@1 / pass^k, persists results."""

from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import uuid

from evals.graders import GRADERS, EvalResult

_REPO_ROOT = Path(__file__).resolve().parent.parent


class BidForgeEvalHarness:
    """Runs Golden Dataset evals across n_trials and records metrics."""

    def __init__(self, test_cases_path: str | Path | None = None) -> None:
        self.test_cases_path = Path(test_cases_path or (_REPO_ROOT / "test_cases.json"))

    def load_cases(
        self,
        test_case_id: str | None = None,
        category: str | None = None,
    ) -> list[dict]:
        cases = json.loads(self.test_cases_path.read_text(encoding="utf-8"))
        if test_case_id:
            cases = [c for c in cases if c["id"] == test_case_id]
        if category:
            cases = [c for c in cases if c.get("category") == category]
        return cases

    async def run_case(self, tc: dict, n_trials: int = 1) -> list[EvalResult]:
        grader_name = tc["grader"]
        grader_fn = GRADERS.get(grader_name)
        if grader_fn is None:
            return [
                EvalResult(
                    tc["id"], grader_name, False, 0.0,
                    f"Unknown grader: {grader_name}", trial=1,
                )
            ]

        results: list[EvalResult] = []
        for trial in range(1, n_trials + 1):
            try:
                res = await grader_fn(tc, trial=trial)
            except Exception as exc:
                res = EvalResult(
                    tc["id"], grader_name, False, 0.0, f"Exception: {exc}", trial=trial
                )
            results.append(res)
        return results

    async def run_all(
        self,
        n_trials: int = 1,
        test_case_id: str | None = None,
        category: str | None = None,
        save_report: bool = True,
    ) -> dict:
        cases = self.load_cases(test_case_id=test_case_id, category=category)
        all_results: list[EvalResult] = []
        case_summaries: list[dict] = []

        for tc in cases:
            trial_results = await self.run_case(tc, n_trials=n_trials)
            all_results.extend(trial_results)

            pass_at_1 = trial_results[0].passed if trial_results else False
            pass_pow_k = all(r.passed for r in trial_results) if trial_results else False
            avg_score = (
                round(sum(r.score for r in trial_results) / len(trial_results), 3)
                if trial_results
                else 0.0
            )
            case_summaries.append(
                {
                    "id": tc["id"],
                    "category": tc.get("category"),
                    "grader": tc["grader"],
                    "pass_at_1": pass_at_1,
                    "pass_pow_k": pass_pow_k,
                    "avg_score": avg_score,
                    "reasoning": trial_results[0].reasoning if trial_results else "",
                }
            )

        total = len(case_summaries)
        pass_at_1_rate = round(sum(1 for c in case_summaries if c["pass_at_1"]) / max(1, total), 4)
        pass_pow_k_rate = round(sum(1 for c in case_summaries if c["pass_pow_k"]) / max(1, total), 4)

        run_id = uuid.uuid4().hex[:12]
        report = {
            "run_id": run_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "n_trials": n_trials,
            "total_cases": total,
            "pass_at_1": pass_at_1_rate,
            "pass_pow_k": pass_pow_k_rate,
            "cases": case_summaries,
            "trials": [asdict(r) for r in all_results],
        }

        if save_report:
            self._persist_report(run_id, report, all_results)

        return report

    def _persist_report(
        self,
        run_id: str,
        report: dict,
        results: list[EvalResult],
    ) -> None:
        results_dir = _REPO_ROOT / "results"
        results_dir.mkdir(exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        out_path = results_dir / f"eval_results_{ts}.json"
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

        try:
            from app.database import SessionLocal
            from app.models.observability import EvalResult as EvalResultRow

            with SessionLocal() as db:
                for r in results:
                    db.add(
                        EvalResultRow(
                            run_id=run_id,
                            grader=f"{r.test_case_id}:{r.grader_name}",
                            passed=r.passed,
                            score=r.score,
                            reasoning=r.reasoning,
                        )
                    )
                db.commit()
        except Exception:
            pass
