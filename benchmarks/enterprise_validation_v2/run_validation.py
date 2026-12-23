"""SP-09 CLI: Chạy tái lập toàn bộ mô phỏng doanh nghiệp (30 seed x 120 kịch bản x A..E) và xuất CSV/JSON/SVG."""
from __future__ import annotations

import argparse
from pathlib import Path
import time

from .evaluator import run_full_enterprise_validation, write_validation_artifacts
from .topology import EVAL_SEEDS


def main() -> int:
    parser = argparse.ArgumentParser(description="Chạy bộ kiểm định mô hình chất lượng dữ liệu doanh nghiệp SP-09")
    parser.add_argument("--seeds", type=int, default=30, help="Số seed kiểm định độc lập (mặc định 30)")
    parser.add_argument(
        "--out-dir",
        type=str,
        default=str(Path(__file__).resolve().parent / "artifacts"),
        help="Thư mục xuất CSV/JSON/SVG",
    )
    args = parser.parse_args()
    seeds = EVAL_SEEDS[: max(1, min(len(EVAL_SEEDS), int(args.seeds)))]

    t0 = time.perf_counter()
    results = run_full_enterprise_validation(eval_seeds=seeds)
    files = write_validation_artifacts(results, Path(args.out_dir))
    elapsed = round(time.perf_counter() - t0, 2)

    print(f"=== SP-09 Enterprise Validation Complete ({len(seeds)} seeds x {results['meta']['n_scenario_templates']} scenarios in {elapsed}s) ===")
    for cfg in ("A", "B", "C", "D", "E"):
        p = results["comparison_A_to_E"][cfg]["pooled"]
        print(
            f"  {cfg}: P={p['precision']*100:5.2f}%  R={p['recall']*100:5.2f}%  F1={p['f1']*100:5.2f}%  "
            f"FPR={p['fpr']*100:5.2f}%  P1_Rec={p['p1_recall']*100:5.2f}%  RCA1={p['rca_top1_accuracy']*100:5.1f}%  "
            f"DnRec={p['downstream_impact_recall']*100:5.1f}%  Recov={p['recovery_detection_accuracy']*100:5.1f}%"
        )
    print("Artifacts written:", len(files))
    for fp in files:
        print(" -", fp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
