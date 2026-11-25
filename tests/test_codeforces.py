import asyncio
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest

from codeforces import CodeforcesUnavailable, ContestFeed


def make_feed(payload):
    session = MagicMock()
    response = MagicMock()
    response.json = AsyncMock(return_value=payload)
    session.get.return_value.__aenter__.return_value = response
    return ContestFeed(session), response


def test_feed_keeps_valid_upcoming_rounds_in_order():
    def row(cid, start):
        return {"id": cid, "name": "Round (Div. 2)", "phase": "BEFORE", "startTimeSeconds": start}

    feed, _ = make_feed(
        {"status": "OK", "result": [None, row(1, 300), row(2, 200), row(2, 200), row(3, "bad"), row(None, 100)]}
    )
    assert [contest["id"] for contest, _ in asyncio.run(feed.upcoming())] == [2, 1]


@pytest.mark.parametrize("payload", [None, [], {"status": "FAILED"}, {"status": "OK", "result": {}}])
def test_invalid_schedule_is_not_an_empty_schedule(payload):
    feed, _ = make_feed(payload)
    with pytest.raises(CodeforcesUnavailable):
        asyncio.run(feed.upcoming())


@pytest.mark.parametrize("error", [aiohttp.ClientConnectionError(), asyncio.TimeoutError(), ValueError("bad json")])
def test_read_failure_is_reported(error):
    feed, response = make_feed(None)
    response.json.side_effect = error
    with pytest.raises(CodeforcesUnavailable):
        asyncio.run(feed.upcoming())
