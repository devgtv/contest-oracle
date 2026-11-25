"""Client for the public Codeforces contest schedule."""

import asyncio

import aiohttp

from contests import filter_upcoming, sort_by_start_time

CONTEST_LIST_URL = "https://codeforces.com/api/contest.list"


class CodeforcesUnavailable(Exception):
    """The schedule could not be retrieved or understood."""


class ContestFeed:
    def __init__(self, session: aiohttp.ClientSession):
        self.session = session

    async def close(self) -> None:
        await self.session.close()

    async def upcoming(self) -> list[tuple[dict, str]]:
        try:
            async with self.session.get(CONTEST_LIST_URL, params={"gym": "false"}) as response:
                response.raise_for_status()
                payload = await response.json()
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
            raise CodeforcesUnavailable(f"Could not read the Codeforces schedule: {exc}") from exc

        if (
            not isinstance(payload, dict)
            or payload.get("status") != "OK"
            or not isinstance(payload.get("result"), list)
        ):
            raise CodeforcesUnavailable("Unexpected response from Codeforces contest.list")
        return sort_by_start_time(filter_upcoming(payload["result"]))
