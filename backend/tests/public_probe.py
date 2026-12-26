"""Bounded read-only validation of your deployed demo. Never prints credentials."""
import asyncio
import json
import math
import re
import sys
import time
from datetime import datetime

import httpx
from websockets.asyncio.client import connect


async def check_history(get, path):
    """The contract: since=0 returns every ball ever bowled, in order."""
    started = time.monotonic()
    balls = (await get(path+"/balls?since=0"))["balls"]
    if [ball["seq"] for ball in balls] != list(range(1,len(balls)+1)):
        raise RuntimeError("The history has a gap")
    print(len(balls),"balls from the start in",round(time.monotonic()-started,2),"s, no gaps")


async def check_questions(api, path):
    """Rules answer easy questions, the real AI understands the others, and nobody answers what the data doesn't say."""
    for question,expected,source in (("What is the score?"," are ","rules"),("Arjun Rao ne kitne run banaye?","Arjun Rao","rules"),
                                     ("Which bowler has been the most expensive?","bowle","rules"),
                                     ("Dev Shah ki batting kaisi rahi?","Dev Shah","groq"),
                                     ("How many runs did Virat Kohli make?",None,"refusal"),("Who will win the match?",None,"refusal")):
        result = (await api.post(path+"/ask",json={"question":question})).raise_for_status().json()
        print(question,"->",result["source"],"|",result["answer"])
        if expected is None and result["source"]!="refusal":
            raise RuntimeError("Expected a refusal")
        if expected and (expected not in result["answer"] or result["source"]!=source):
            raise RuntimeError("Question not understood. Check the AI key and its quota")


async def check_commentary(get, path):
    balls = (await get(path+"/balls?since="+str(await newest(get)-60)))["balls"]
    by_ai = [ball["commentary"] for ball in balls if ball["commentary_source"]=="groq_template"]
    print(len(by_ai),"of the last",len(balls),"balls have a line by the AI, such as:",*by_ai[-3:],sep="\n  ")
    if not by_ai:
        raise RuntimeError("No commentary by the AI")


async def newest(get):
    return next(match["seq"] for match in await get("/api/matches") if match["id"]=="demo")


async def verify(base, *, local=False):
    if not local and not re.fullmatch(r"https://krikbuzz-live(?:-[a-z0-9-]+)?\.onrender\.com", base):
        raise ValueError("Expected your krikbuzz-live Render service origin")
    path = "/api/matches/demo"
    async with httpx.AsyncClient(base_url=base, timeout=90) as api:
        async def get(url):
            return (await api.get(url)).raise_for_status().json()

        if await get("/api/health") != {"status":"ok"}:
            raise RuntimeError("Health check failed")
        samples = []
        for _ in range(7):
            a = time.time()*1000
            server = (await get("/api/clock"))["unix_ms"]
            b = time.time()*1000
            samples.append((b-a,server-(a+b)/2))
        # CI uses one OS clock. For a remote host intersect all offset bounds:
        # the server timestamp must lie between sending the request and receiving it.
        low = max(mid - duration/2 for duration,mid in samples)
        high = min(mid + duration/2 + 1 for duration,mid in samples)
        if low > high:
            raise RuntimeError("Clock changed during calibration")
        offset = 0 if local else (low+high)/2
        uncertainty = 0 if local else (high-low)/2

        start = await newest(get)
        uri = base.replace("http","ws",1)+"/ws?matchId=demo&since="
        barrier = asyncio.Barrier(64)
        windows, latencies, recovery = [], [], []

        async def fan(i):
            cursor = start
            events = []
            for wave in range(2):
                if wave:
                    await asyncio.sleep(.75 if local else 6.5)
                began = time.monotonic()
                async with connect(uri+str(cursor),open_timeout=30) as ws:
                    await barrier.wait()
                    if i==0:
                        windows.append(await newest(get))
                    await barrier.wait()
                    boundary = windows[wave]
                    if wave and boundary-cursor < 2:
                        raise RuntimeError("Not enough missed balls to validate replay")
                    while cursor < boundary+10:
                        event = json.loads(await ws.recv())
                        received = time.time()*1000
                        if event["type"]!="ball":
                            continue
                        if event["seq"]!=cursor+1 or event["matchId"]!="demo":
                            raise RuntimeError("Gap, duplicate, or match mismatch")
                        cursor += 1
                        events.append(event)
                        if wave and cursor==boundary:
                            recovery.append((time.monotonic()-began)*1000)
                        if cursor>boundary:
                            latencies.append(received+offset-datetime.fromisoformat(event["timestamp"]).timestamp()*1000)
                    if wave==0 and i%2:
                        ws.transport.abort()
            return events

        async with asyncio.timeout(150):
            cohorts = await asyncio.gather(*(fan(i) for i in range(64)))
        history = (await get(path+"/balls?since="+str(start)))["balls"]
        expected = history[:windows[-1]+10-start]
        if any(events!=expected for events in cohorts):
            raise RuntimeError("Replay differs from persisted history")
        await check_history(get,path)
        if len(latencies)!=1280 or len(recovery)!=64:
            raise RuntimeError("Incomplete cohort")
        latencies.sort()
        print("64 clients, 1280 live samples, 64 reconnects, all streams match REST")
        print("p50/p95/p99/max ms", [round(latencies[math.ceil(len(latencies)*p/100)-1],2)
                                      for p in (50,95,99,100)])
        print("clock uncertainty ms", round(uncertainty,2), "max catch-up ms",round(max(recovery),2))
        if min(latencies)+uncertainty < 0:
            raise RuntimeError("Clock skew exceeds calibration bounds")
        if max(latencies)+uncertainty >= 1000:
            raise RuntimeError("Cannot establish subsecond delivery for every sample")
        if not local:
            async with connect(uri+str(await newest(get)),open_timeout=30) as ws:
                print("WebSocket compression:",ws.response.headers.get("Sec-WebSocket-Extensions") or "off")
            await check_commentary(get,path)
            await check_questions(api,path)


if __name__=="__main__":
    asyncio.run(verify(sys.argv[1].rstrip("/")))
