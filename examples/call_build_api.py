"""Submit a build to the Build API and poll it until completion."""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

import httpx


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--artifact-id")
    parser.add_argument("--base-url", default="http://127.0.0.1:8001")
    parser.add_argument("--token-env", default="THESAURUS_BUILD_TOKEN")
    parser.add_argument("--timeout", type=float, default=600)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    token = os.getenv(args.token_env)
    if not token:
        raise SystemExit(f"missing token in {args.token_env}")

    headers = {"Authorization": f"Bearer {token}"}
    config = Path(args.config)
    corpus = Path(args.corpus)
    with httpx.Client(base_url=args.base_url, headers=headers, timeout=60) as client:
        with config.open("rb") as config_file, corpus.open("rb") as corpus_file:
            data = {"serve": "false"}
            if args.artifact_id:
                data["artifact_id"] = args.artifact_id
            response = client.post(
                "/builds",
                files={
                    "config": (config.name, config_file, "text/yaml"),
                    "corpus": (corpus.name, corpus_file, "application/x-ndjson"),
                },
                data=data,
            )
        response.raise_for_status()
        job = response.json()["data"]
        build_id = job["build_id"]
        print(f"build {build_id}: {job['status']}")

        deadline = time.monotonic() + args.timeout
        while time.monotonic() < deadline:
            job = client.get(f"/builds/{build_id}").json()["data"]
            print(
                f"  {job['status']:<10} {job['phase']:<10} "
                f"{job['progress']:5.1%} {job['message']}"
            )
            if job["status"] in {"succeeded", "failed", "cancelled"}:
                break
            time.sleep(1)
        else:
            raise SystemExit(f"build {build_id} did not finish within {args.timeout}s")

        result = client.get(f"/builds/{build_id}/result")
        if result.status_code != 200:
            print(json.dumps(job, indent=2))
            return 1
        print(json.dumps(result.json()["data"], ensure_ascii=False, indent=2))
        return 0 if job["status"] == "succeeded" else 1


if __name__ == "__main__":
    raise SystemExit(main())
