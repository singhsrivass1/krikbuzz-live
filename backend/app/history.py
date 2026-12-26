"""The balls of each match, kept in memory as ready-made JSON text.

A fan who reconnects, or anyone who asks for every ball since the start, used to cost one
database row and one JSON conversion per ball. After two hours of play that froze the live
feed. Now the database is only asked for balls this server has not seen yet.

The database stays the truth. A ball is stored there before it is added here, and a server that
restarts, or misses a message from another server, reads the missing balls back in order.
"""
import asyncio

KEEP = 20_000  # newest balls in memory: about 14 hours of play, 25 MB. Older ones stay in the database
PAGE = 500


def newest_seq(db, match):
    with db.transaction() as conn:
        row = conn.execute("SELECT seq FROM matches WHERE id=?", (match,)).fetchone()
        return row["seq"] if row else None


def stored_balls(db, match, since, limit):
    with db.transaction() as conn:
        rows = conn.execute("SELECT seq,payload FROM balls WHERE match_id=? AND seq>? ORDER BY seq LIMIT ?",
                            (match, since, limit)).fetchall()
        return [(row["seq"], row["payload"]) for row in rows]


class History:
    """One match. balls[0] is ball number `first`, and there is never a gap."""

    def __init__(self, db, match):
        self.db, self.match = db, match
        self.first, self.balls = 1, []
        self.loading = asyncio.Lock()

    @property
    def last(self):
        return self.first + len(self.balls) - 1

    def add(self, seq, text):
        """Remember a new ball. Out of order means one was missed: catch_up() will read both."""
        if seq != self.last + 1:
            return
        self.balls.append(text)
        if len(self.balls) >= KEEP + PAGE:
            del self.balls[:PAGE]
            self.first += PAGE

    async def catch_up(self):
        """Load what this server has not seen. Returns the newest seq, or None for an unknown match."""
        newest = await asyncio.to_thread(newest_seq, self.db, self.match)
        if newest is None or newest <= self.last:
            return newest
        async with self.loading:
            if newest - self.last > KEEP:
                self.first, self.balls = newest - KEEP + 1, []
            while self.last < newest:
                rows = await asyncio.to_thread(stored_balls, self.db, self.match, self.last, PAGE)
                for seq, text in rows:
                    self.add(seq, text)
                if not rows:
                    break
        return newest

    async def pages(self, since, through):
        """Every ball after `since`, up to `through`, as lists of JSON text in order."""
        while since < through:
            if since + 1 < self.first:  # older than memory
                limit = min(PAGE, through - since, self.first - 1 - since)
                page = [text for _, text in await asyncio.to_thread(stored_balls, self.db, self.match, since, limit)]
            else:
                start = since + 1 - self.first
                page = self.balls[start:start + min(PAGE, through - since)]
            if not page:
                return
            yield page
            since += len(page)
