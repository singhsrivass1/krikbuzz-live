"""Try the real AI with your own key, to see how good its lines and choices are: python -m tests.try_ai

Needs GROQ_API_KEY in backend/.env. It makes 14 calls and stores nothing.
"""
import asyncio

import httpx

from app import questions
from app.commentary import INSTRUCTIONS, KINDS, Commentary, fits
from app.config import Settings
from app.insights import Insights
from tests.test_questions import play


async def main():
    settings = Settings.from_env()
    if not settings.groq_key:
        raise SystemExit("Add GROQ_API_KEY to backend/.env first.")
    async with httpx.AsyncClient() as client:
        editor = Insights(None, settings, client, None, None)

        async def show(instruction, facts, **options):
            answer = await editor.request(instruction, facts, **options)
            if instruction == INSTRUCTIONS:
                for line in (answer or {}).get("lines") or []:
                    print("  used   " if fits(line, kind) else "  refused", line)
            return answer
        writer = Commentary(ask_ai=show)
        writer.save = lambda kind, lines: None
        for kind in KINDS:
            print(f"{kind}:")
            print(f"  {await writer.write_more(kind)} lines passed the check")
            await asyncio.sleep(8)  # the free plan allows only a few calls a minute
        story = play(150, seed=3)
        for question in ("Rao ki batting kaisi rahi?", "Which over cost the most?", "Will Mumbai win?", "How many runs did Virat Kohli make?"):
            picks = await editor.understand(question, story)
            print(question, picks, "->", picks is not None and (questions.answer(picks, story) or "refused"))
            await asyncio.sleep(8)


if __name__ == "__main__":
    asyncio.run(main())
