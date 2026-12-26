"""The only place that talks to the AI, on Groq's free plan.

The free plan allows 10 calls a minute and 100 a day, but for each model. So ask() goes through a list
of models. One that has no calls left, or is too slow, is left alone for a while and the next one is
asked. When none can answer the result is None, and every feature has a plan B for that.
"""
import asyncio
import json
import logging
import time

import httpx

URL = "https://api.groq.com/openai/v1/chat/completions"
SMALL, LARGE, WRITER = "openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.8-27b"
FOR_FANS = (LARGE, SMALL, WRITER)  # the best one first. For background jobs: SMALL picks highlights, WRITER writes
QUICKLY = {SMALL: {"reasoning_effort": "low", "include_reasoning": False},
           LARGE: {"reasoning_effort": "low", "include_reasoning": False},
           WRITER: {"reasoning_effort": "none", "reasoning_format": "hidden"}}


class AI:
    def __init__(self, key, client):
        self.key, self.client = key, client
        self.resting = {}  # model -> when it may be asked again

    async def ask(self, instruction, data, models=FOR_FANS, seconds=3, **options):
        """The JSON object of the first model that gives one, or None. Each model gets `seconds`."""
        for model in models if self.key else ():
            if time.monotonic() >= self.resting.get(model, 0):
                try:
                    async with asyncio.timeout(seconds):
                        return await self.call(model, instruction, data, options)
                except (TimeoutError, httpx.TransportError):
                    self.resting[model] = time.monotonic() + 60
                    logging.warning("%s was too slow or out of reach", model)
                except (httpx.HTTPStatusError, ValueError, KeyError, TypeError, IndexError) as error:
                    logging.warning("%s gave no usable answer: %s", model, repr(error)[:80])
        return None

    async def call(self, model, instruction, data, options):
        reply = await self.client.post(URL, headers={"Authorization": "Bearer " + self.key}, json={
            "model": model, "response_format": {"type": "json_object"}, "max_completion_tokens": 500,
            **QUICKLY[model], **options,
            "messages": [{"role": "system", "content": instruction}, {"role": "user", "content": json.dumps(data)}]})
        if reply.status_code == 429:  # no calls left: Groq says how many seconds to wait
            self.resting[model] = time.monotonic() + float(reply.headers.get("retry-after") or 60)
        reply.raise_for_status()
        choice = reply.json()["choices"][0]
        answer = json.loads(choice["message"]["content"])
        if choice["finish_reason"] != "stop" or not isinstance(answer, dict):
            raise ValueError("Not a complete JSON object")
        return answer
