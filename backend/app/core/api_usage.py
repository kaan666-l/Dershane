"""Show which old root addresses clients still use. Reads the server's access records.

    Get-Content access.log | python -m backend.app.core.api_usage

Removing the old addresses is a separate decision and needs "Eski adres: 0" over a full period of use.
"""
import json
import sys
from collections import Counter

from backend.app.core.request_log import VERSION

SERVICE_CHECKS = {"/", "/health", "/ready"}


def measure(lines):
    """Count requests per kind of address, and the old addresses one by one."""
    kinds, old = Counter(), Counter()
    for line in lines:
        try:
            entry = json.loads(line[line.find("{"):])  # A log collector may have put a time in front.
            method, route, status = entry["method"], entry["route"], entry["status"]
        except (ValueError, KeyError, TypeError):
            continue  # Not an access record.
        if method == "OPTIONS" or route in SERVICE_CHECKS:
            continue  # Browser preflight and the service checks have one address only.
        if route == "unmatched":
            kinds["unmatched"] += (status or 500) >= 400  # The others are API documents and redirects.
        elif route.startswith(VERSION + "/"):
            kinds["current"] += 1
        else:
            kinds["old"] += 1
            old[method, route] += 1
    return kinds, old


def report(lines):
    kinds, old = measure(lines)
    yield f"Yeni adres: {kinds['current']}"
    yield f"Eski adres: {kinds['old']}"
    yield f"Adresi bulunamayan veya kurumu bilinmeyen istek: {kinds['unmatched']}"
    for (method, route), count in old.most_common():
        yield f"{count:>7}  {method} {route}"


if __name__ == "__main__":
    print(*report(sys.stdin), sep="\n")
