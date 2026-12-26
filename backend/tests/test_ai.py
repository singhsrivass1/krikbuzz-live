"""The connection to the AI: three models take turns, and a failure is always a quick None."""
import asyncio
import json
import time
import unittest

import httpx

from app.ai import AI, FOR_FANS, LARGE, SMALL, WRITER
from tests.fake_ai import says

FIRST, SECOND, _ = FOR_FANS


class AiConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.replies, self.asked = {}, []  # model -> its reply, and the requests that came in
        self.client = httpx.AsyncClient(transport=httpx.MockTransport(self.reply))
        self.addAsyncCleanup(self.client.aclose)
        self.ai = AI("fixture", self.client)

    async def reply(self, request):
        body = json.loads(request.content)
        self.asked.append(body)
        reply = self.replies.get(body["model"], says({"from": body["model"]}))
        if isinstance(reply, Exception):
            raise reply
        if reply == "hang":
            await asyncio.sleep(30)
        return reply

    def models(self):
        """Which models were asked since the last look."""
        found = [body["model"] for body in self.asked]
        self.asked.clear()
        return found

    async def test_the_next_model_helps_when_one_has_no_calls_left(self):
        self.assertEqual(await self.ai.ask("Hello", {}), {"from": FIRST})
        self.replies[FIRST] = httpx.Response(429, headers={"retry-after": "864"})
        self.assertEqual(await self.ai.ask("Hello", {}), {"from": SECOND})
        self.assertEqual(self.models(), [FIRST, FIRST, SECOND])
        self.assertAlmostEqual(self.ai.resting[FIRST] - time.monotonic(), 864, delta=2)  # Groq says how long
        self.assertEqual(await self.ai.ask("Hello", {}), {"from": SECOND})
        self.assertEqual(self.models(), [SECOND])  # the first one is not even asked now
        self.ai.resting[FIRST] = time.monotonic() - 1
        del self.replies[FIRST]
        self.assertEqual(await self.ai.ask("Hello", {}), {"from": FIRST})

    async def test_when_all_calls_are_used_up_the_answer_is_an_instant_none(self):
        for model in FOR_FANS:
            self.replies[model] = httpx.Response(429)
        self.assertIsNone(await self.ai.ask("Hello", {}))
        self.assertEqual(self.models(), list(FOR_FANS))
        self.assertIsNone(await self.ai.ask("Hello", {}))
        self.assertEqual(self.models(), [])

    async def test_a_slow_model_is_left_alone_for_a_minute(self):
        self.replies[FIRST] = "hang"
        begin = time.monotonic()
        self.assertEqual(await self.ai.ask("Hello", {}, seconds=.2), {"from": SECOND})
        self.assertLess(time.monotonic() - begin, 1)
        self.assertEqual(await self.ai.ask("Hello", {}, seconds=.2), {"from": SECOND})
        self.assertEqual(self.models(), [FIRST, SECOND, SECOND])

    async def test_every_useless_reply_moves_on_to_the_next_model(self):
        for reply in (httpx.Response(200, text="not json"), httpx.Response(200, json={"choices": []}), says({"ok": 1}, finish="length"),
                      httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": "[1]"}}]}),
                      httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": None}}]}),
                      httpx.Response(200, json=[]), httpx.Response(401), httpx.Response(503), httpx.ConnectError("offline")):
            self.ai.resting.clear()
            self.replies[FIRST] = reply
            self.assertEqual(await self.ai.ask("Hello", {}), {"from": SECOND}, reply)

    async def test_each_model_gets_the_options_it_understands(self):
        for model in (SMALL, LARGE, WRITER):
            await self.ai.ask("Hello", {"score": "Virat ने"}, models=(model,), temperature=0)
        small, large, writer = self.asked
        self.assertEqual((small["reasoning_effort"], small["include_reasoning"], small["temperature"]), ("low", False, 0))
        self.assertEqual(large["reasoning_effort"], "low")
        self.assertEqual((writer["model"], writer["reasoning_effort"], writer["reasoning_format"]), (WRITER, "none", "hidden"))
        self.assertEqual(small["messages"][0], {"role": "system", "content": "Hello"})
        self.assertEqual(json.loads(small["messages"][1]["content"]), {"score": "Virat ने"})

    async def test_without_a_key_nothing_is_sent(self):
        self.assertIsNone(await AI("", self.client).ask("Hello", {}))
        self.assertEqual(self.asked, [])


if __name__ == "__main__":
    unittest.main()
