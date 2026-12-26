"""Check a real completed innings and its stored, model-selected highlights."""
import asyncio
import httpx
from app.insights import highlights


async def verify():
    async with httpx.AsyncClient(base_url="https://krikbuzz-live-nfux.onrender.com",timeout=80) as api:
        path="/api/matches/demo"
        async def get(url):
            return (await api.get(path+url)).raise_for_status().json()

        for _ in range(23):
            recaps=(await get("/summaries"))["summaries"]
            for item in recaps:
                if item["summary_source"]!="groq_selection":
                    continue
                seq=item["ball_seq"]
                event=(await get("/balls?since="+str(seq-1)))["balls"][0]
                assert event["seq"]==seq and event["scoreboard"]["complete"]
                facts=highlights(event["scoreboard"])
                picks=item["summary"]
                assert len(picks)==len(set(picks))==3 and set(picks)<=set(facts) and facts[0] in picks
                print("Verified stored Groq selection",seq,picks,flush=True)
                return
            await asyncio.sleep(16)
        raise AssertionError("No recent model-selected recap found")


if __name__=="__main__":
    asyncio.run(verify())
