"""Evaluate a harder query set with negatives and precision@k."""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

from thesaurus_search import SearchClient


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifact", default="../01-smoke/artifact")
    parser.add_argument("--queries", default="queries.json")
    parser.add_argument("--output", default="results.json")
    args = parser.parse_args()

    root = Path(__file__).parent
    artifact = (root / args.artifact).resolve()
    cases = json.loads((root / args.queries).read_text(encoding="utf-8"))
    client = SearchClient.open(artifact)

    rows = []
    for case in cases:
        response = client.search(
            case["query"],
            mode=case.get("mode", "fuzzy"),
            language=case.get("language"),
            limit=5,
        )
        ids = [hit.document_id for hit in response.hits]
        expected = set(case["expected"])
        top1 = set(ids[:1])
        top3 = set(ids[:3])
        precision1 = len(top1 & expected) / 1 if ids else 0.0
        precision3 = len(top3 & expected) / len(top3) if top3 else 0.0
        recall5 = len(top3 & expected) / len(expected) if expected else (0.0 if ids else 1.0)
        rank = next((ids.index(item) + 1 for item in expected if item in ids), None)
        rows.append(
            {
                "id": case["id"],
                "query": case["query"],
                "expected": sorted(expected),
                "ids": ids,
                "precision@1": round(precision1, 4),
                "precision@3": round(precision3, 4),
                "recall@5": round(recall5, 4),
                "rank": rank,
                "ms": response.took_ms,
            }
        )

    positives = [row for row in rows if row["expected"]]
    negatives = [row for row in rows if not row["expected"]]
    report = {
        "artifact": str(artifact),
        "queries": len(rows),
        "positive_queries": len(positives),
        "negative_queries": len(negatives),
        "precision@1": round(statistics.fmean(row["precision@1"] for row in rows), 4),
        "precision@3": round(statistics.fmean(row["precision@3"] for row in rows), 4),
        "recall@5": round(statistics.fmean(row["recall@5"] for row in rows), 4),
        "mrr_positive": round(
            statistics.fmean(
                1 / row["rank"] if row["rank"] else 0.0 for row in positives
            ),
            4,
        ),
        "negative_false_positive_rate": round(
            statistics.fmean(1.0 if row["ids"] else 0.0 for row in negatives), 4
        ),
        "avg_ms": round(statistics.fmean(row["ms"] for row in rows), 3),
        "rows": rows,
    }
    (root / args.output).write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(
        f"{report['queries']} queries | precision@1 {report['precision@1']:.3f} | "
        f"precision@3 {report['precision@3']:.3f} | recall@5 {report['recall@5']:.3f} | "
        f"MRR {report['mrr_positive']:.3f} | "
        f"negative FP {report['negative_false_positive_rate']:.3f}"
    )
    print("| query | expected | top5 ids | P@1 | P@3 | R@5 |")
    print("|---|---|---|---:|---:|---:|")
    for row in rows:
        print(
            f"| {row['id']} | {', '.join(row['expected']) or '-'} | "
            f"{', '.join(row['ids']) or '-'} | {row['precision@1']:.2f} | "
            f"{row['precision@3']:.2f} | {row['recall@5']:.2f} |"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
