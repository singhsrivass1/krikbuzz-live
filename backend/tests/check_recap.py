"""On the live site: the AI chose highlights for a real innings, and code can prove every one: python -m tests.check_recap"""
import asyncio

import httpx

SITE = "https://krikbuzz-live-nfux.onrender.com"


async def verify():
    async with httpx.AsyncClient(base_url=SITE + "/api/matches/demo", timeout=80) as api:
        for _ in range(23):  # an innings takes about five minutes
            for item in (await api.get("/summaries")).raise_for_status().json()["summaries"]:
                if item["summary_source"] == "fallback":
                    continue
                ball = (await api.get(f"/balls?since={item['ball_seq'] - 1}")).raise_for_status().json()["balls"][0]
                if "highlights" not in ball:
                    continue  # stored by the version before 26 December
                assert ball["seq"] == item["ball_seq"] and ball["scoreboard"]["complete"]
                assert len(set(item["summary"])) == 3 and set(item["summary"]) <= set(ball["highlights"])
                assert ball["highlights"][0] in item["summary"]
                print("ok  chosen by the AI", item["summary_source"], item["summary"], "from", len(ball["highlights"]), "facts")
                return
            await asyncio.sleep(16)
        raise AssertionError("No innings with highlights chosen by the AI")


if __name__ == "__main__":
    asyncio.run(verify())
