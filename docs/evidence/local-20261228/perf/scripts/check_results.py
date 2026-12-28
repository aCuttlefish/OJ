#!/usr/bin/env python3
"""Offline verification of the released S1 CSVs. No third-party dependencies."""
import csv
import json
import pathlib
from math import ceil

folder = pathlib.Path(__file__).resolve().parents[1] / "results"
if not __debug__:
    raise SystemExit("Run without -O. This verifier uses assertions.")
for index in (1, 2, 3):
    root = folder / f"results-{index:02}"
    obj = json.loads((root / "summary.json").read_text(encoding="utf-8"))
    with (root / "requests.csv").open(newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == obj["attempts"] == obj["accepted"] == obj["distinct_users"] == 50
    assert {int(r["client"]) for r in rows} == set(range(1, 51))
    assert len({int(r["submission_id"]) for r in rows}) == 50
    assert obj["http"] == {"202": 50} and obj["error_pct"] == 0
    assert obj["final_status"] == {"WA": 50} and obj["poll_errors"] == 0
    start, end, terminal, submit_ms = [], [], [], []
    for r in rows:
        assert (r["http"], r["outcome"], r["final_status"], r["poll_errors"]) == (
            "202", "ACCEPTED", "WA", "0")
        a, b, c = [int(r[k]) for k in ("start_ns", "end_ns", "terminal_ns")]
        assert a < b < c and int(r["poll_count"]) > 0
        assert (b-a)/1e6 == float(r["submit_ms"])
        assert (c-a)/1e6 == float(r["total_ms"])
        start.append(a)
        end.append(b)
        terminal.append(c)
        submit_ms.append((b-a)/1e6)
    assert max(start) < min(end) and obj["client_peak_overlap"] == 50
    assert (max(start)-min(start))/1e6 == obj["dispatch_spread_ms"]
    p50, p99 = [sorted(submit_ms)[ceil(len(rows)*p/100)-1] for p in (50, 99)]
    assert p50 == obj["accepted_p50_ms"] and p99 == obj["accepted_p99_ms"]
    assert obj["s1_observed"] == ("MET" if p99 < 100 else "NOT_MET")
    batch = (max(terminal)-min(start))/1e6
    assert batch == obj["batch_observed_ms"]
    print(f"Round {index} | 50/50 accepted | P50 {p50:.2f} ms | P99 {p99:.2f} ms | "
          f"50 WA | observed {batch/1000:.2f} s | S1 {obj['s1_observed']}")
