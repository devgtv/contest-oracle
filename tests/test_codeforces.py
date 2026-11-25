import asyncio
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest

import codeforces
from codeforces import CodeforcesUnavailable, ContestFeed


def make_feed(payload):
    session = MagicMock()
    response = MagicMock()
    response.json = AsyncMock(return_value=payload)
    session.get.return_value.__aenter__.return_value = response
    return ContestFeed(session), response


def test_feed_keeps_valid_upcoming_rounds_in_order(monkeypatch):
    monkeypatch.setattr(codeforces, "time", lambda: 100)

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


def test_concurrent_readers_share_even_an_empty_result():
    async def run():
        feed, response = make_feed(None)
        started, release = asyncio.Event(), asyncio.Event()

        async def read():
            started.set()
            await release.wait()
            return {"status": "OK", "result": []}

        response.json.side_effect = read
        first = asyncio.create_task(feed.upcoming())
        await started.wait()
        second = asyncio.create_task(feed.upcoming())
        release.set()
        assert await asyncio.gather(first, second) == [[], []]
        feed.session.get.assert_called_once()

    asyncio.run(run())


def test_cached_round_disappears_as_soon_as_it_starts(monkeypatch):
    clock = [10.0]
    monkeypatch.setattr(codeforces, "time", lambda: clock[0])
    monkeypatch.setattr(codeforces, "monotonic", lambda: clock[0])
    row = {"id": 1, "name": "Round (Div. 3)", "phase": "BEFORE", "startTimeSeconds": 20}
    feed, _ = make_feed({"status": "OK", "result": [row]})
    assert asyncio.run(feed.upcoming()) == [(row, "🟢")]
    clock[0] = 20
    assert asyncio.run(feed.upcoming()) == []
    assert feed.session.get.call_count == 1
    clock[0] += codeforces.CACHE_SECONDS
    assert asyncio.run(feed.upcoming()) == []
    assert feed.session.get.call_count == 2


def test_failed_refresh_backs_off_and_recovers(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(codeforces, "monotonic", lambda: clock[0])
    feed, response = make_feed(None)
    response.json.side_effect = [asyncio.TimeoutError(), {"status": "OK", "result": []}]
    for _ in range(2):
        with pytest.raises(CodeforcesUnavailable):
            asyncio.run(feed.upcoming())
    assert feed.session.get.call_count == 1
    clock[0] += codeforces.FAILURE_COOLDOWN_SECONDS
    assert asyncio.run(feed.upcoming()) == []
    assert feed.session.get.call_count == 2
