"""Client for the public Codeforces contest schedule."""

import asyncio
from time import monotonic, time

import aiohttp

from contests import filter_upcoming, sort_by_start_time

CONTEST_LIST_URL = "https://codeforces.com/api/contest.list"
CACHE_SECONDS = 300
FAILURE_COOLDOWN_SECONDS = 30


class CodeforcesUnavailable(Exception):
    """The schedule could not be retrieved or understood."""


class ContestFeed:
    def __init__(self, session: aiohttp.ClientSession):
        self.session = session
        self._lock = asyncio.Lock()
        self._snapshot: list[tuple[dict, str]] | None = None
        self._valid_until = 0.0
        self._retry_after = 0.0

    async def close(self) -> None:
        await self.session.close()

    async def upcoming(self) -> list[tuple[dict, str]]:
        """Share one refresh across the polling loop and simultaneous slash commands."""
        async with self._lock:
            now = monotonic()
            if now < self._retry_after:
                raise CodeforcesUnavailable("Waiting to retry Codeforces after a failed request")
            if self._snapshot is None or now >= self._valid_until:
                try:
                    self._snapshot = await self._fetch()
                except CodeforcesUnavailable:
                    self._retry_after = monotonic() + FAILURE_COOLDOWN_SECONDS
                    raise
                self._valid_until = monotonic() + CACHE_SECONDS

            now_ts = time()
            return [
                (contest, emoji)
                for contest, emoji in self._snapshot
                if contest.get("startTimeSeconds") is None or contest["startTimeSeconds"] > now_ts
            ]

    async def _fetch(self) -> list[tuple[dict, str]]:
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
