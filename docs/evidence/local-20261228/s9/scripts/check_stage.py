"""One step of run_s9.sh. Only the ephemeral B copy is modified."""
import difflib
import hashlib
import http.client
import json
import os
import secrets
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

if not __debug__:
    raise SystemExit("Assertions required.")
stage = sys.argv[1]
assert stage in ("A", "B", "A2")
work = Path(os.environ["WORK"]).resolve()
out = Path(os.environ["S9_OUT"]).resolve()
a = (Path(os.environ["OJ_REPO"])/"services/ai-agent").resolve()
b = work/"ai_B"
source = b if stage == "B" else a
orig = "【AI 诊断结论（Mock 模式：不调用外部大模型，但仍会真实调用判题沙箱）】"
tag = "【S9 演练版本 B】"
session = work/"session.tmp"
state = {} if stage == "A" else json.loads(session.read_text())
pids = {s: int(os.environ["OJ_LOCAL_"+s+"_PID"]) for s in ["GATEWAY","PROBLEM","WORKER","AI"]}
print(f"\nS9 {stage} | {datetime.now(timezone.utc).isoformat()}")
manifest = {}
for path in sorted(a.glob("app/**/*.py")):
    rel = path.relative_to(a).as_posix()
    raw = path.read_bytes()
    if stage == "A":
        dst = b/rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if rel == "app/narrative.py":
            old = raw.decode("utf-8")
            assert old.count(orig) == 1
            new = old.replace(orig, tag+orig)
            dst.write_text(new, encoding="utf-8")
            diff = difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                        fromfile="A/"+rel, tofile="B/"+rel, n=0)
            (out/"A-to-B.diff").write_text("".join(diff), encoding="utf-8")
        else:
            dst.write_bytes(raw)
    manifest[rel] = hashlib.sha256((source/rel).read_bytes()).hexdigest()
assert manifest and set(manifest) == {p.relative_to(source).as_posix() for p in source.glob("app/**/*.py")}
for name, pid in pids.items():
    os.kill(pid, 0)
    if name == "AI":
        assert Path(f"/proc/{pid}/cwd").resolve() == source, "AI working directory mismatch"
starts = {key: int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19])
          for key, pid in pids.items()}
print("PIDs", " ".join(f"{key}={pid}" for key,pid in pids.items()))
print("app/narrative.py SHA-256", manifest["app/narrative.py"])


def request(path, data=None, expected=200, port=8080):
    headers = {"Content-Type":"application/json","Idempotency-Key":uuid.uuid4().hex}
    if "token" in state and port == 8080:
        headers["Authorization"] = "Bearer " + state["token"]
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        start = time.perf_counter_ns()
        c.request("POST" if data is not None else "GET", path,
                  json.dumps(data).encode() if data is not None else None, headers)
        res = c.getresponse()
        payload = res.read()
        ms = (time.perf_counter_ns()-start)/1e6
        obj = json.loads(payload)
        assert res.status == expected, (path,res.status)
        if path != "/health":
            assert obj["code"] == 0, (path,obj["code"])
        return obj,ms,res.status
    finally:
        c.close()


def submit(expected):
    op = "+" if expected == "AC" else "-"
    body = {"problem_id":1, "language":"python", "code":f"a,b=map(int,input().split())\nprint(a{op}b)\n"}
    start = time.perf_counter_ns()
    obj,ms,status = request("/api/v1/submissions",body,202)
    sid = obj["data"]["submission_id"]
    assert obj["data"]["status"] == "PENDING" and sid > 0
    for _ in range(60):
        time.sleep(.2)
        rec = request("/api/v1/submissions/"+str(sid))[0]["data"]
        if rec["status"] in ("PENDING", "JUDGING"):
            continue
        assert rec["status"] == expected and rec["id"] == sid
        if expected == "AC":
            assert rec["passed_cases"] == rec["total_cases"] == 5
        print(f"POST A+B -> HTTP {status}, id={sid}, {ms:.3f} ms; verdict={expected} "
              f"({rec['passed_cases']}/{rec['total_cases']})")
        return {"submit_http":status,"id":sid,"verdict":rec["status"],"passed_cases":rec["passed_cases"],
                "total_cases":rec["total_cases"],"accept_ms":ms,
                "observed_ms":(time.perf_counter_ns()-start)/1e6}
    raise RuntimeError("No terminal outcome in the test window")


for i in range(70):
    try:
        health = request("/health",port=8082)[0]
        if health.get("status") == "ok" and health.get("service") == "ai-agent":
            break
    except OSError:
        pass
    time.sleep(.2)
else:
    raise RuntimeError("ai-agent health check failed")
if stage == "A":
    user = {"username":"s9_"+secrets.token_hex(5),"password":secrets.token_hex(18)}
    request("/api/v1/auth/register",user,201)
    data = request("/api/v1/auth/login",user)[0]["data"]
    assert data["user"]["role"] == "user"
    state["token"] = data["token"]
    state["wrong"] = submit("WA")
    session.write_text(json.dumps(state),encoding="utf-8")
body = {"submission_id":state["wrong"]["id"],"stream":False,"mode":"fix",
        "user_question":"请解释第一个失败样例。检查批次 " + {"A":"1","B":"2","A2":"3"}[stage],
        "history":[]}
reply,elapsed,status_code = request("/api/v1/ai/diagnose",body)
d = reply["data"]
assert d["mock"] is True and d["degraded"] is False and d["cached"] is False
header = d["analysis"].splitlines()[0]
assert header == (tag+orig if stage == "B" else orig)
trace = d["tool_trace"]
assert [(t["tool"], t["status"]) for t in trace] == [("get_submission_context","ok"), ("run_dry_judge","ok")]
print(f"POST diagnose -> HTTP {status_code}, code={reply['code']}, mock={d['mock']}, cached={d['cached']}, "
      f"degraded={d['degraded']}, {elapsed:.3f} ms")
print("Output:", header)
print("Tools:", " ".join(t["tool"]+"="+t["status"] for t in trace))
obj,_,problem_http = request("/api/v1/problems/1")
assert obj["data"]["id"] == 1
correct = submit("AC")
evidence = {"stage":stage,"checked_utc":datetime.now(timezone.utc).isoformat(),
            "pids":pids,"start_ticks":starts,"app_py_sha256":manifest,
            "ai_cwd_matches_source":True,"ai_health":health,
            "diagnostic_request":body,"diagnostic_http":status_code,"diagnostic_ms":elapsed,
            "diagnostic_response":reply, "problem_http":problem_http,
            "baseline_submission":state["wrong"],"correct_submission":correct}
(out/(stage+".json")).write_text(json.dumps(evidence,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
