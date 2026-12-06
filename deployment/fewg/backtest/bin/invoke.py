"""Shared implementation for the three immutable, role-specific executables."""

from datetime import datetime
from http.client import HTTPConnection, HTTPException
import json
import re
import sys

ENGINE = "fewg-strike-engine-backtest"
LIMIT = 2 * 1024 * 1024


def run(skill, args):
    if (len(args) != 4 or args[::2] != ["--session-id", "--decision-time"]
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", args[1])
            or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])", args[3])
            or args[3].endswith("-00:00")):
        raise ValueError("expected --session-id ID --decision-time ISO8601_WITH_OFFSET")
    datetime.fromisoformat(args[3].replace("Z", "+00:00"))
    body = json.dumps(dict(skill=skill, mode="REPLAY", session_id=args[1], decision_time=args[3]))
    # http.client does not follow redirects or consult proxy/credential environment.
    conn = HTTPConnection(ENGINE, 8080, timeout=15)
    try:
        conn.request("POST", "/invoke", body, {"Content-Type": "application/json"})
        response = conn.getresponse()
        data = response.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise ValueError("oversized engine result")
        result = json.loads(data)
        if (not isinstance(result, dict) or result.get("publishable") is not False
                or result.get("publication_state") != "WITHHELD" or result.get("mode") != "REPLAY"
                or result.get("deployment_scope") != "backtest"):
            raise ValueError("invalid diagnostic result")
        print(json.dumps(result, allow_nan=False))
        return 0 if response.status == 200 and result.get("status") != "blocked" else 3
    finally:
        conn.close()


def main(skill):
    try:
        return run(skill, sys.argv[1:])
    except (ValueError, OSError, EOFError, HTTPException):
        print('{"status":"blocked","reason":"invalid_request_or_engine_unavailable","publishable":false}')
        return 3
