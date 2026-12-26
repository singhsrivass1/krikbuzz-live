"""Keeps the free server awake, without using up the free database.

Render stops a free server after 15 minutes without visitors, and the next fan then waits about
a minute. So the server visits its own public address every 10 minutes: round the clock until the
results are out, and after that from 8 AM to midnight in India, to stay inside the 750 free hours
a month that all apps on the account share.

The database is free for a limited number of hours too. That is why the match pauses when nobody
has used the site for a while (see Hub.idle). These visits don't count, and don't touch the database.
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

import httpx

logger = logging.getLogger(__name__)
INDIA = timezone(timedelta(hours=5, minutes=30))
ROUND_THE_CLOCK_UNTIL = "2027-01-12"  # the results come out on 11 January
EVERY_SECONDS = 600


def should_stay_awake(now):
    return now.date().isoformat() < ROUND_THE_CLOCK_UNTIL or now.hour >= 8


async def keep_awake(public_url):
    async with httpx.AsyncClient(timeout=30) as http:
        while True:
            await asyncio.sleep(EVERY_SECONDS)
            if should_stay_awake(datetime.now(INDIA)):
                try:
                    await http.get(f"{public_url.rstrip('/')}/api/health")
                except httpx.HTTPError as error:
                    logger.warning("Keep-awake visit failed: %s", type(error).__name__)
