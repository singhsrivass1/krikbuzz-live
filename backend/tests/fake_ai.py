"""Stands in for the AI service, so that no test needs a key or the internet."""
import json

import httpx


def says(data, finish="stop"):
    return httpx.Response(200, json={"choices": [{"finish_reason": finish, "message": {"content": json.dumps(data)}}]})


class FakeAI:
    """Answers with `reply`: a JSON object, a ready response, an error to raise, or a function of (system, facts)."""

    def __init__(self, reply=None):
        self.reply, self.calls = {} if reply is None else reply, []

    def __call__(self, request):
        system, user = (message["content"] for message in json.loads(request.content)["messages"])
        self.calls.append({"system": system, "facts": json.loads(user)})
        reply = self.reply(system, json.loads(user)) if callable(self.reply) else self.reply
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, httpx.Response) else says(reply)
