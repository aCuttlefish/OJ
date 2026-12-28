"""Helper for fault.sh. Communicates only with the local isolated OJ services."""
import http.client
import json
import os
import secrets
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

stage, case = sys.argv[1:]
work = Path(os.environ["WORK"])
session = work / "auth.tmp"
pids = {key: int(os.environ["OJ_LOCAL_" + key + "_PID"])
        for key in ["GATEWAY", "PROBLEM", "WORKER", "AI"]}
now = time.perf_counter
auth = {}
if stage != "before":
    auth = json.loads(session.read_text())
assert not sys.flags.optimize, "test requires assertions"


def api(path, body=None, port=8080, stream=False):
    headers = {"Content-Type": "application/json", "Idempotency-Key": uuid.uuid4().hex}
    if "token" in auth and port == 8080:
        headers["Authorization"] = "Bearer " + auth["token"]
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=12)
    start = now()
    try:
        c.request("POST" if body is not None else "GET", path,
                  None if body is None else json.dumps(body).encode(), headers)
        res = c.getresponse()
        data = res.read()
        elapsed = (now()-start)*1000
        return res.status, data.decode() if stream else json.loads(data), elapsed
    finally:
        c.close()


def register():
    body = {"username": "demo_" + secrets.token_hex(5), "password": secrets.token_hex(12)}
    assert api("/api/v1/auth/register", body)[0] == 201
    status, obj, _ = api("/api/v1/auth/login", body)
    assert status == 200 and obj["code"] == 0 and obj["data"]["user"]["role"] == "user"
    auth["token"] = obj["data"]["token"]


def read_problem():
    status, obj, elapsed = api("/api/v1/problems/1")
    assert status == 200 and obj["code"] == 0 and obj["data"]["id"] == 1
    print(f"GET problem 1 -> HTTP {status}, {elapsed:.3f} ms")


def submit(expected):
    code = "a,b=map(int,input().split())\nprint(" + ("a+b" if expected == "AC" else "a-b") + ")\n"
    began = now()
    status, obj, ms = api("/api/v1/submissions", {"problem_id": 1, "language": "python", "code": code})
    assert status == 202 and obj["code"] == 0 and obj["data"]["status"] == "PENDING"
    sid = obj["data"]["submission_id"]
    print(f"POST A+B -> HTTP 202, id={sid}, {ms:.3f} ms")
    for _ in range(60):
        time.sleep(.2)
        status, obj, _ = api("/api/v1/submissions/" + str(sid))
        assert status == 200 and obj["data"]["id"] == sid
        outcome = obj["data"]["status"]
        if outcome not in ("PENDING", "JUDGING"):
            print(f"GET submission {sid} -> {outcome}, observed at {(now()-began)*1000:.3f} ms")
            assert outcome == expected
            return sid
    raise RuntimeError("No terminal result in observation window")


def diagnose(question, expected, sse=False):
    body = {"submission_id": auth["sid"], "user_question": question, "mode": "fix", "stream": sse}
    status, obj, ms = api("/api/v1/ai/diagnose", body, stream=sse)
    if sse:
        assert status == 200 and "event: token" in obj and "event: error" in obj and "50302" in obj
        assert obj.index("event: token") < obj.index("event: error") and "event: done" not in obj
        print(f"POST diagnose SSE -> HTTP 200, token before error 50302, {ms:.3f} ms")
        return
    print(f"POST diagnose -> HTTP {status}, code={obj['code']}, {ms:.3f} ms", end="")
    assert obj["code"] == expected
    if expected == 50301:
        assert status == 503
        print(", circuit open" if "circuit breaker is open" in obj["message"] else ", transport failure")
        return
    assert status == 200 and obj["data"]["analysis"]
    data = obj["data"]
    assert not data["cached"] and data["mock"] == (case == "s3" or stage == "before")
    assert data["degraded"] == (expected == 50302)
    print(f", mock={data['mock']}, cached={data['cached']}, degraded={data['degraded']}")
    if expected == 50302:
        print("Rule output:", json.dumps(data["analysis"][:180], ensure_ascii=False))


class Downstream(BaseHTTPRequestHandler):
    samples = 0

    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        if self.path != "/v1/chat/completions":
            self.send_error(404)
            return
        Downstream.samples += 1
        self.send_response(503)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"error":{"message":"local service unavailable"}}')


def inspect_processes():
    for key, pid in pids.items():
        if key == "AI" and stage == "during":
            assert not Path("/proc", str(pid)).exists()
            continue
        os.kill(pid, 0)
    print("PIDs", " ".join(f"{key}={pid}" for key,pid in pids.items() if not (key == "AI" and stage == "during")))
    if "pid" in auth:
        assert all(pids[k] == auth["pid"][k] for k in ("GATEWAY", "PROBLEM", "WORKER"))
        if stage == "after":
            assert pids["AI"] != auth["pid"]["AI"]


print(f"{case.upper()} / {stage} / {time.strftime('%Y-%m-%d %H:%M:%S %z')}")
inspect_processes()
if stage == "before":
    register()
    auth["pid"] = pids
    auth["sid"] = submit("WA")
    diagnose("执行前诊断", 0)
    session.write_text(json.dumps(auth))
elif stage == "during":
    for _ in range(4):
        diagnose("停机中诊断", 50301)
    auth["after_failure"] = now()
    session.write_text(json.dumps(auth))
    read_problem()
    submit("AC")
else:
    for _ in range(50):
        try:
            if api("/health", port=8082)[1]["status"] == "ok":
                break
        except OSError:
            pass
        time.sleep(.2)
    else:
        raise RuntimeError("The restarted diagnosis service did not become healthy")
    print("GET ai-agent /health -> ok")
    if case == "s3":
        delay = max(0, 15.5 - (now()-auth["after_failure"]))
        print(f"Allowing the 15 s circuit-breaker cooldown (remaining wait {delay:.3f} s)")
        time.sleep(delay)
        diagnose("重新启动后的诊断", 0)
        read_problem()
        print(f"Successful diagnostic observed {now()-auth['after_failure']:.3f} s after last failed request; scheduled check, not minimum recovery time.")
        print("PASS: same-build process restart only. No upgrade or rollback tested.")
    else:
        with ThreadingHTTPServer(("127.0.0.1", 18082), Downstream) as httpd:
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            print("Local model stub -> HTTP 503; AI mock disabled")
            for _ in range(2):
                count = Downstream.samples
                diagnose("模型失败时的诊断", 50302)
                assert Downstream.samples > count
                print("Model stub received", Downstream.samples - count, "request(s)")
            diagnose("模型失败时的诊断", 50302, True)
            read_problem()
            submit("AC")
            httpd.shutdown()
        print("PASS: local upstream HTTP 503, JSON and SSE rule fallback. No external provider contacted.")
