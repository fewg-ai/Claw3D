#!/usr/bin/env python3
"""Print the id of the cron job with an exact name from `cron list --json`.

Reads the JSON document on stdin. Exit codes: 0 = parsed (id printed,
or nothing when the job is genuinely absent); 2 = unparseable input.
Callers must treat a non-zero exit as a lookup failure, never as an
absent job (issue #21).
"""

import json
import sys


def main() -> int:
    name = sys.argv[1]
    try:
        doc = json.load(sys.stdin)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return 2
    jobs = doc.get("jobs", doc) if isinstance(doc, dict) else doc
    if not isinstance(jobs, list):
        return 2
    for job in jobs:
        if isinstance(job, dict) and job.get("name") == name:
            print(job.get("id", ""))
            return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
