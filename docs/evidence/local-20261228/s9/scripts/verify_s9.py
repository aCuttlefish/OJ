"""Check the three saved response records without a running server."""
import json
import sys
from pathlib import Path

if not __debug__:
    raise SystemExit("Assertions required.")
root = Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parents[1]/"results"
rows = [json.loads((root/(s+".json")).read_text(encoding="utf-8")) for s in ("A","B","A2")]
assert [r["stage"] for r in rows] == ["A","B","A2"]
for service in ("GATEWAY","PROBLEM","WORKER"):
    assert len({(r["pids"][service],r["start_ticks"][service]) for r in rows}) == 1
assert len({r["pids"]["AI"] for r in rows}) == 3
assert len({r["start_ticks"]["AI"] for r in rows}) == 3
assert len({r["diagnostic_request"]["user_question"] for r in rows}) == 3
assert len({r["diagnostic_request"]["submission_id"] for r in rows}) == 1
assert len({r["correct_submission"]["id"] for r in rows}) == 3
manifests = [r["app_py_sha256"] for r in rows]
assert manifests[0] == manifests[2] and set(manifests[0]) == set(manifests[1])
modified = {key for key, value in manifests[0].items() if manifests[1][key] != value}
assert modified == {"app/narrative.py"}
def schema(value):
    if isinstance(value,dict):
        return {key:schema(val) for key,val in value.items()}
    if isinstance(value,list):
        return [schema(v) for v in value]
    return type(value).__name__
a = rows[0]["diagnostic_response"]
header = a["data"]["analysis"].splitlines()[0]
assert header.startswith("【AI 诊断结论")
for r in rows:
    d = r["diagnostic_response"]["data"]
    assert r["ai_health"]["status"] == "ok" and r["ai_cwd_matches_source"]
    assert r["diagnostic_http"] == 200 and r["diagnostic_response"]["code"] == 0
    assert schema(r["diagnostic_response"]) == schema(a)
    assert d["cached"] is False and d["degraded"] is False and d["mock"] is True
    assert [(t["tool"],t["status"]) for t in d["tool_trace"]] == [
        ("get_submission_context","ok"),("run_dry_judge","ok")]
    expected = ("【S9 演练版本 B】" if r["stage"] == "B" else "") + header
    assert d["analysis"].splitlines()[0] == expected
    assert r["problem_http"] == 200
    assert r["baseline_submission"]["id"] == r["diagnostic_request"]["submission_id"]
    assert r["baseline_submission"]["verdict"] == "WA"
    ok = r["correct_submission"]
    assert ok["submit_http"] == 202 and ok["verdict"] == "AC"
    assert ok["passed_cases"] == ok["total_cases"] == 5
print("PASS: A -> B -> A. Only app/narrative.py changed in the AI copy.")
print("PASS: same response schema, three cache misses, three fresh 5/5 AC submissions.")
print("PASS: gateway, problem, worker PIDs and process start ticks unchanged.")
