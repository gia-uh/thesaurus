"""Evaluate the smoke-test artifact with a curated query set."""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

from thesaurus_search import SearchClient


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifact", default="artifact")
    parser.add_argument("--queries", default="queries.json")
    parser.add_argument("--output", default="results.json")
    args = parser.parse_args()

    root = Path(__file__).parent
    artifact = (root / args.artifact).resolve()
    query_path = (root / args.queries).resolve()
    cases = json.loads(query_path.read_text(encoding="utf-8"))
    client = SearchClient.open(artifact)

    rows = []
    for case in cases:
        result = client.search(
            case["query"],
            mode=case.get("mode", "fuzzy"),
            language=case.get("language"),
            limit=5,
        )
        ids = [hit.document_id for hit in result.hits]
        expected = case["expected"]
        rank = next((ids.index(item) + 1 for item in expected if item in ids), None)
        row = {
            "id": case["id"],
            "query": case["query"],
            "mode": result.mode.value,
            "language": case.get("language"),
            "expected": expected,
            "ids": ids,
            "rank": rank,
            "top1": rank == 1,
            "top5": rank is not None,
            "ms": result.took_ms,
            "terms": [
                {
                    "term": term.term,
                    "reason": term.reason.value,
                    "edit_distance": term.edit_distance,
                }
                for term in result.query_terms
            ],
        }
        if case.get("compare_mode"):
            comparison = client.search(
                case["query"],
                mode=case["compare_mode"],
                language=case.get("language"),
                limit=5,
            )
            row["comparison_mode"] = comparison.mode.value
            row["comparison_ids"] = [hit.document_id for hit in comparison.hits]
        rows.append(row)

    top1 = sum(row["top1"] for row in rows)
    top5 = sum(row["top5"] for row in rows)
    reciprocal = statistics.fmean(1 / row["rank"] if row["rank"] else 0 for row in rows)
    latencies = sorted(row["ms"] for row in rows)
    p95 = latencies[min(len(latencies) - 1, int(round(0.95 * (len(latencies) - 1))))]
    report = {
        "artifact": str(artifact),
        "documents": client.stats.documents,
        "fields": client.stats.fields,
        "forms": client.stats.forms,
        "units": client.stats.units,
        "terms": client.stats.terms,
        "query_count": len(rows),
        "top1": top1,
        "top5": top5,
        "mrr": round(reciprocal, 4),
        "avg_ms": round(statistics.fmean(latencies), 3),
        "p95_ms": round(p95, 3),
        "rows": rows,
    }
    (root / args.output).write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(
        f"artifact: {report['documents']} docs, {report['fields']} fields, "
        f"{report['forms']} forms, {report['terms']} terms"
    )
    print(f"top1 {top1}/{len(rows)} | top5 {top5}/{len(rows)} | MRR {reciprocal:.4f}")
    print(f"latency avg {report['avg_ms']} ms | p95 {report['p95_ms']} ms")
    print()
    print("| query | mode | top5 ids | rank | ms |")
    print("|---|---|---|---:|---:|")
    for row in rows:
        rank = row["rank"] if row["rank"] is not None else "-"
        print(
            f"| {row['id']} | {row['mode']} | {', '.join(row['ids']) or '-'} | "
            f"{rank} | {row['ms']} |"
        )
    typo_rows = [row for row in rows if row.get("comparison_mode")]
    if typo_rows:
        print()
        print("| typo query | fuzzy ids | exact ids |")
        print("|---|---|---|")
        for row in typo_rows:
            print(
                f"| {row['id']} | {', '.join(row['ids']) or '-'} | "
                f"{', '.join(row.get('comparison_ids', [])) or '-'} |"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
