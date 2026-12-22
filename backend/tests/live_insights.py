"""Three synthetic Groq requests with no live customer data."""
import asyncio
import httpx
from app.config import Settings
from app.insights import Insights, options
from app.cricket import initial_state, transition


async def check():
    settings = Settings.from_env()
    if not settings.groq_key:
        raise SystemExit("Set GROQ_API_KEY in the backend environment first.")
    state = initial_state()
    state["legal_balls"] = 119
    _,event = transition(state,bat_runs=6)
    event["seq"] = 120
    async with httpx.AsyncClient(timeout=4) as client:
        editor = Insights(None,settings,client,None)
        result = await editor.enrich(event)
        question = "Who is the top scorer?"
        choices = options(question,event["scoreboard"])
        picks = await editor.choose("Choose the clearest answer",dict(question=question,choices=choices))
        print(result)
        if not picks or "fallback" in result.values():
            raise SystemExit("Live check incomplete. Check credentials, quota, latency and model format.")
        print(choices[picks[0]])


if __name__ == "__main__":
    asyncio.run(check())
