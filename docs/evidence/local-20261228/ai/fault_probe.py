#!/usr/bin/env python3
"""Offline tests of the unmodified analysis service. No live credentials or external model."""
from __future__ import annotations
import argparse, asyncio, csv, http.server, json, logging, os, socket, sys, threading, time
from contextlib import asynccontextmanager
from pathlib import Path
from statistics import median
import httpx, uvicorn

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("project", type=Path, help="Local OJ checkout root (contains services/)")
parser.add_argument("--out", type=Path, default=Path("probe"))
parser.add_argument("--repeat", type=int, default=10)
parser.add_argument("--with-default-timeout", action="store_true", help="also test one silent 25 s upstream")
args = parser.parse_args()
assert 1 <= args.repeat <= 100
args.out.mkdir(parents=True, exist_ok=True)
project = args.project.resolve()
agent_dir = project / "services" / "ai-agent"
sys.path[0:0] = [str(agent_dir), str(agent_dir / "tests")]
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
from conftest import DETAIL_TLE, DownstreamStub, make_settings, build_app, parse_sse, tokens_text
from app.config import Settings
logging.disable(logging.WARNING)
rows = []
first_example = None
modes = {401:"upstream-401", 429:"upstream-429", 0:"read-timeout"}
class LocalProvider(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        return
    def do_POST(self):
        srv = self.server
        srv.calls += 1
        status = srv.status
        body = self.rfile.read(int(self.headers['Content-Length']))
        assert self.path == '/v1/chat/completions'
        assert json.loads(body)["stream"] is True
        if status == 0:
            # Simulate a provider that stays silent longer than the client's timeout.
            time.sleep(srv.pause)
            return
        if status == 200:
            # Controlled output for observing request coalescing, not real advice.
            time.sleep(0.15)
            part = {"id":"local","created":0,"model":"local","object":"chat.completion.chunk",
                    "choices":[{"index":0,"delta":{"content":"Local test fixture."},"finish_reason":"stop"}]}
            data = ("data: "+json.dumps(part)+"\n\ndata: [DONE]\n\n").encode()
            mime = 'text/event-stream'
        else:
            data = json.dumps({"error":{"message":"injected failure","type":"fixture"}}).encode()
            mime = 'application/json'
        self.send_response(status)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(data)))
        self.end_headers()
        self.wfile.write(data)

@asynccontextmanager
async def active(provider, timeout):
    provider.pause = timeout + max(0.5, 0.1*timeout)
    origin = "http://127.0.0.1:"+str(provider.server_port)+"/v1"
    settings = make_settings(llm_mock_mode=False, llm_api_key='local-fixture',
        llm_base_url=origin, llm_timeout_seconds=timeout, llm_model="local")
    stub = DownstreamStub(detail=DETAIL_TLE)
    app, _, cache = build_app(stub, settings=settings)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app,access_log=False,log_level="error",ws="none",lifespan="on"))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("local server failed to start")
                await asyncio.sleep(.01)
            async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{port}',trust_env=False,
                        timeout=max(8,timeout+5),headers={"X-User-Id":"2","X-User-Role":"user"}) as client:
                yield client,stub,cache
        finally:
            server.should_exit=True
            await task

endpoint = "/api/v1/ai/diagnose"
async def probe(client, provider, stub, cache, failure, stream, limit, i):
    global first_example
    payload = {"submission_id":1001, "stream":stream}
    provider.status = failure
    before=provider.calls
    t0=time.perf_counter_ns()
    first=None
    async with client.stream("POST",endpoint,json=payload) as resp:
        text=""
        async for part in resp.aiter_text():
            text+=part
            if stream and first is None and "\n\n" in text:
                first=(time.perf_counter_ns()-t0)/1e6
        elapsed=(time.perf_counter_ns()-t0)/1e6
        if stream:
            assert "text/event-stream" in resp.headers.get("content-type","")
            events=parse_sse(text)
            names=[evt["event"] for evt in events]
            assert names[0]=="token" and names[-1]=="error" and "done" not in names
            code=events[-1]["data"]["code"]
            assert events[-1]["data"]["degraded"] is True
            analysis=tokens_text(events)
            if first_example is None and i>0:
                first_example=analysis
                (args.out/"example.sse").write_text(text,encoding="utf-8")
        else:
            body=json.loads(text)
            assert body["data"]["degraded"] is True and not body["data"]["cached"]
            code=body["code"]
            analysis=body["data"]["analysis"]
        assert "基础错因分析" in analysis and "TLE" in analysis
        assert (resp.status_code,code)==(200,50302)
        assert provider.calls-before==1 and not cache.store and not stub.judge_requests
        if i>0:
            rows.append(dict(failure=modes[failure],mode="SSE" if stream else "JSON",trial=i,
                sdk_timeout_ms=round(limit*1000),http=resp.status_code,code=code,cache_entries=len(cache.store),
                upstream_calls=provider.calls-before,judge_calls=len(stub.judge_requests),
                first_sse_ms="" if first is None else round(first,3),total_ms=round(elapsed,3)))

def display(group):
    vals=[r["total_ms"] for r in group]
    first=[r["first_sse_ms"] for r in group if r["first_sse_ms"]!=""]
    initial=f'{median(first):8.2f}' if first else '       -'
    r=group[0]
    print(f'{r["failure"]:<14} {r["mode"]:<4} {r["sdk_timeout_ms"]:6} {len(group):3}   {r["http"]}  {r["code"]} {initial}   {median(vals):8.2f} {max(vals):8.2f}',flush=True)

async def main():
    with http.server.ThreadingHTTPServer(("127.0.0.1",0),LocalProvider) as provider:
        provider.calls = 0
        threading.Thread(target=provider.serve_forever,daemon=True).start()
        print("Local Uvicorn + real SDK; local provider stub, test detail and in-memory cache.")
        print("S6  Times in ms. First = first full SSE frame. Total = complete response.")
        print("Fault          Mode  Limit   n  HTTP   Code  First50    Total50      Max",flush=True)
        async with active(provider,0.500) as (client,stub,cache):
            # One warm-up for each response format. Same submission, no changes.
            for stream in (False,True):
                await probe(client,provider,stub,cache,429,stream,0.50,0)
            for failure in modes:
                for stream in (False,True):
                    start=len(rows)
                    for i in range(1,args.repeat+1):
                        await probe(client,provider,stub,cache,failure,stream,0.50,i)
                    display(rows[start:])
            print("Validated fallback for TLE, no cache write, no judge call.",flush=True)
        if args.with_default_timeout:
            timeout = Settings().llm_timeout_seconds
            async with active(provider,timeout) as (client,stub,cache):
                await probe(client,provider,stub,cache,429,True,timeout,0)
                await probe(client,provider,stub,cache,0,True,timeout,1)
                display(rows[-1:])
        with (args.out/"measurements.csv").open("w",encoding="utf-8",newline="") as f:
            writer=csv.DictWriter(f,fieldnames=rows[0]);writer.writeheader();writer.writerows(rows)

        # The provider responds with a controlled text stream after 150 ms.
        async with active(provider,2.0) as (client,stub,cache):
            provider.status=200
            before=provider.calls
            payload={"submission_id":1001,"stream":False}
            replies=await asyncio.gather(*(client.post(endpoint,json=payload) for _ in range(10)))
            assert all(r.status_code==200 and r.json()["code"]==0 and
                r.json()["data"]["analysis"]=="Local test fixture." for r in replies)
            n_cached=sum(r.json()["data"]["cached"] for r in replies)
            same={"requests":len(replies),"context_reads":len(stub.problem_requests),
                  "model_calls":provider.calls-before,"cached_flag":n_cached,"cache_entries":len(cache.store)}
            assert (same["context_reads"],same["model_calls"],same["cached_flag"],same["cache_entries"])==(10,1,9,1),same
            print(f'S5  10 identical requests, {same["context_reads"]} context reads, {same["model_calls"]} provider call, {n_cached} reused.')
            hits=cache.hits
            r=await client.post(endpoint,json={**payload,"stream":True},headers={"X-User-Id":"3"})
            denied={"http":r.status_code,"code":r.json()["code"],"extra_cache_hits":cache.hits-hits,
              "extra_model_calls":provider.calls-before-1,"extra_judge_calls":len(stub.judge_requests),
              "sse":"text/event-stream" in r.headers.get("content-type","")}
            assert tuple(denied.values())==(403,40301,0,0,0,False),denied
            print("S7  Different owner: 403 / 40301 before SSE, 0 added model or judge calls.")
            r=await client.post(endpoint,json={**payload,"user_question":"new question"})
            changed={"http":r.status_code,"code":r.json()["code"],"cached":r.json()["data"]["cached"],"extra_model_calls":provider.calls-before-1}
            assert tuple(changed.values())==(200,0,False,1),changed
            print("S5  Changed question: 1 new call. No live provider was used.")
            (args.out/"reuse.json").write_text(json.dumps({"same":same,"denied":denied,"changed":changed},indent=2)+"\n")
        provider.shutdown()
if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Please run without -O so assertions are active")
    asyncio.run(main())

