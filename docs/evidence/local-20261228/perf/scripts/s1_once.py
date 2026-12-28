#!/usr/bin/env python3
"""Measure a single 50-user burst on a dedicated local OJ gateway. Python 3.10+."""
import argparse
import csv
import http.client
import json
import math
import secrets
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path

N = 50
PATH = "/api/v1/submissions"
PAYLOAD = json.dumps({"problem_id": 5, "language": "python",
                      "code": 'import time\ntime.sleep(0.3)\nprint("wrong")\n'}).encode()
TERMINAL = {"AC", "WA", "TLE", "MLE", "CE", "RE", "SE"}
CLOCK = time.perf_counter_ns


def api(port, path, body=None, token=None):
    """Single request over loopback. Never follow redirects or print response bodies."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        conn.request("GET" if body is None else "POST", path,
                     None if body is None else json.dumps(body).encode(), headers)
        res = conn.getresponse()
        parsed = decode(res.read())
        return res.status, parsed
    finally:
        conn.close()


def decode(raw):
    try:
        parsed = json.loads(raw)
    except (ValueError, UnicodeError):
        return {}
    if isinstance(parsed, dict) and parsed.get("code") == 0:
        data = parsed.get("data")
        if isinstance(data, dict):
            return data
    return {}


def login(port, accounts):
    if accounts is not None:
        pool = json.loads(accounts.read_text(encoding="utf-8-sig"))
        if not isinstance(pool, list) or len(pool) != N or any(
            not isinstance(a, dict) or set(a) != {"username", "password"}
            or any(not isinstance(v, str) or not v.strip() for v in a.values())
            for a in pool
        ):
            raise SystemExit("Expected exactly 50 test accounts with username and password.")
        if len({a["username"].strip() for a in pool}) != N:
            raise SystemExit("The account file must contain 50 distinct usernames.")
    else:
        prefix = "s1_" + secrets.token_hex(5)
        pool = [{"username": f"{prefix}_{i}", "password": secrets.token_hex(15)}
                for i in range(N)]
    tokens, user_ids = [], set()
    for i, body in enumerate(pool, 1):
        if accounts is None:
            code, data = api(port, "/api/v1/auth/register", body)
            if code != 201 or data.get("role") != "user":
                raise SystemExit(f"Registration failed at #{i} (HTTP {code}). No submissions sent.")
        code, data = api(port, "/api/v1/auth/login", body)
        user = data.get("user") or {}
        if code != 200 or not data.get("token") or user.get("role") != "user" or not user.get("id"):
            raise SystemExit(f"Login failed at #{i} (HTTP {code}). No submissions sent.")
        tokens.append(data["token"])
        user_ids.add(user["id"])
    if len(user_ids) != N:
        raise SystemExit("Expected 50 distinct user IDs. No submissions sent.")
    return tokens


def classify(status, raw):
    if status != 202:
        return f"HTTP_{status}", None
    data = decode(raw)
    sid = data.get("submission_id")
    if type(sid) is not int or sid <= 0 or data.get("status") != "PENDING":
        return "INVALID_202", None
    return "ACCEPTED", sid


def burst(port, tokens):
    gate = threading.Barrier(N, timeout=12)
    with ExitStack() as stack:
        connections = [http.client.HTTPConnection("127.0.0.1", port, timeout=8) for _ in tokens]
        for c in connections:
            stack.callback(c.close)
            c.connect()  # TCP setup excluded from submit_ms
        def submit(i):
            c = connections[i]
            headers = {"Authorization": "Bearer " + tokens[i],
                       "Idempotency-Key": uuid.uuid4().hex, "Content-Type": "application/json"}
            gate.wait()
            start = CLOCK()
            status = None
            try:
                c.request("POST", PATH, PAYLOAD, headers)
                r = c.getresponse()
                status = r.status
                raw = r.read()
                end = CLOCK()
                outcome, sid = classify(status, raw)
            except (OSError, http.client.HTTPException) as exc:
                end = CLOCK()
                outcome, sid = type(exc).__name__, None
            return dict(client=i+1, http=status, outcome=outcome, submission_id=sid,
                        start_ns=start, end_ns=end, submit_ms=(end-start)/1e6,
                        final_status="WAIT" if sid else "NOT_ACCEPTED",
                        poll_count=0, poll_errors=0, terminal_ns=None, total_ms=None)
        with ThreadPoolExecutor(max_workers=N) as pool:
            rows = list(pool.map(submit, range(N)))
    ids = Counter(r["submission_id"] for r in rows if r["submission_id"] is not None)
    for r in rows:
        if ids[r["submission_id"]] > 1:
            r.update(outcome="DUPLICATE_ID", final_status="NOT_ACCEPTED")
    return rows


def poll(port, tokens, rows):
    """Pace detail lookups and issue no further POST requests."""
    pending = [row for row in rows if row["outcome"] == "ACCEPTED"]
    deadline = min(r["start_ns"] for r in rows) + 60 * 10**9
    def check(row):
        if CLOCK() >= deadline:
            return
        row["poll_count"] += 1
        sid = row["submission_id"]
        try:
            code, body = api(port, f"{PATH}/{sid}", token=tokens[row["client"]-1])
        except (OSError, http.client.HTTPException):
            row["poll_errors"] += 1
            return
        status = body.get("status")
        if code != 200 or body.get("id") != sid or status not in TERMINAL | {"PENDING", "JUDGING"}:
            row["poll_errors"] += 1
        elif status in TERMINAL:
            end = CLOCK()
            row.update(final_status=status, terminal_ns=end, total_ms=(end-row["start_ns"])/1e6)
    with ThreadPoolExecutor(max_workers=4) as pool:
        while pending and CLOCK() < deadline:
            time.sleep(1)
            list(pool.map(check, pending))
            pending = [r for r in pending if r["final_status"] == "WAIT"]
    for row in pending:
        row["final_status"] = "POLL_TIMEOUT"


def percentile(values, p):
    return sorted(values)[math.ceil(len(values)*p/100)-1] if values else None


def summarize(rows):
    accepted = [r for r in rows if r["outcome"] == "ACCEPTED"]
    times = [r["submit_ms"] for r in accepted]
    start = min(r["start_ns"] for r in rows)
    last = max(r["start_ns"] for r in rows)
    done = [r["terminal_ns"] for r in accepted if r["terminal_ns"] is not None]
    p99 = percentile(times, 99)
    overlap = max(sum(r["start_ns"] <= x["start_ns"] < r["end_ns"] for r in rows) for x in rows)
    return {
        "attempts": len(rows), "client_peak_overlap": overlap,
        "dispatch_spread_ms": (last-start)/1e6,
        "http": dict(Counter(str(r["http"] or "NO_RESPONSE") for r in rows)),
        "outcomes": dict(Counter(r["outcome"] for r in rows)), "accepted": len(accepted),
        "rejected_or_error": len(rows)-len(accepted),
        "error_pct": 100*(len(rows)-len(accepted))/len(rows),
        "accepted_p50_ms": percentile(times, 50), "accepted_p99_ms": p99,
        "s1_observed": ("INCOMPLETE" if len(rows) != N or overlap != N else
                        "MET" if len(times) == N and p99 < 100 else "NOT_MET"),
        "final_status": dict(Counter(r["final_status"] for r in accepted)),
        "poll_errors": sum(r["poll_errors"] for r in rows),
        "observed_terminal": len(done),
        "batch_observed_ms": (max(done)-start)/1e6 if len(done) == N else None
    }


def save(rows, params):
    out = params.out
    with (out/"requests.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    obj = {"start_utc": params.start, "gateway": f"127.0.0.1:{params.port}",
           "distinct_users": N, "task": json.loads(PAYLOAD), "clock": "perf_counter_ns",
           "connection": "preconnected, no HTTP warmup on submission sockets",
           "percentile": "nearest rank", "poll_target_interval_s": 1,
           "poll_threads": 4, "poll_window_s": 60, **summarize(rows)}
    (out/"summary.json").write_text(json.dumps(obj, indent=2)+"\n", encoding="utf-8")
    return obj


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new directory for this batch")
    parser.add_argument("--port", type=int, default=8080, help="local gateway port")
    pool = parser.add_mutually_exclusive_group(required=True)
    pool.add_argument("--accounts", type=Path, help="private JSON file with 50 test accounts")
    pool.add_argument("--fresh-disposable-db", action="store_true",
                      help="register 50 temporary users only in a dedicated disposable database")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Invalid port")
    args.out.mkdir(mode=0o700, parents=True, exist_ok=False)
    code, problem = api(args.port, "/api/v1/problems/5")
    if code != 200 or problem.get("id") != 5:
        raise SystemExit("Problem 5 unavailable. No submissions sent.")
    tokens = login(args.port, args.accounts)
    print("S1 | 50 student accounts authenticated | one submission each", flush=True)
    args.start = datetime.now(timezone.utc).isoformat()
    rows = burst(args.port, tokens)
    obj = save(rows, args)
    print("Acceptance (HTTP 202 + unique IDs):", obj["accepted"], "of 50")
    print("HTTP:", obj["http"], "| outcomes:", obj["outcomes"])
    print("Client overlap:", obj["client_peak_overlap"], "| dispatch spread (ms):", obj["dispatch_spread_ms"])
    print("Accepted P50 / P99 (ms):", obj["accepted_p50_ms"], "/", obj["accepted_p99_ms"])
    print("S1 in this run:", obj["s1_observed"], "| polling accepted IDs...", flush=True)
    poll(args.port, tokens, rows)
    obj = save(rows, args)
    print("Terminal statuses:", obj["final_status"], "| poll errors:", obj["poll_errors"])
    print("Observed batch duration, including polling (ms):", obj["batch_observed_ms"])
    if obj["accepted"] != N or obj["final_status"] != {"WA": N} or obj["poll_errors"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
