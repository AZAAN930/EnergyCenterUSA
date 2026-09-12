"""Async robots.txt policy backed by Python's deterministic parser."""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

from ecusa_lead_engine.crawling.errors import CrawlError
from ecusa_lead_engine.crawling.fetcher import WebsiteFetchAdapter

SITEMAP_LINE = re.compile(r"^\s*Sitemap\s*:\s*(https?://\S+)\s*$", re.I | re.M)


@dataclass(frozen=True, slots=True)
class RobotsRules:
    parser: RobotFileParser | None
    user_agent: str
    sitemap_urls: tuple[str, ...] = ()
    delay_seconds: float = 0

    def allows(self, url: str) -> bool:
        return self.parser is None or self.parser.can_fetch(self.user_agent, url)


class RobotsPolicy:
    def __init__(self, fetcher: WebsiteFetchAdapter, user_agent: str) -> None:
        self._fetcher = fetcher
        self._user_agent = user_agent

    async def load(self, starting_url: str) -> RobotsRules:
        parsed = urlsplit(starting_url)
        robots_url = urlunsplit((parsed.scheme, parsed.netloc, "/robots.txt", "", ""))
        try:
            page = await self._fetcher.fetch(
                robots_url,
                starting_url=starting_url,
                metadata=True,
            )
        except CrawlError:
            return RobotsRules(None, self._user_agent)
        text = page.body.decode("utf-8", errors="replace")
        parser = RobotFileParser()
        parser.set_url(robots_url)
        parser.parse(text.splitlines())
        crawl_delay = parser.crawl_delay(self._user_agent) or 0
        request_rate = parser.request_rate(self._user_agent)
        rate_delay = request_rate.seconds / request_rate.requests if request_rate else 0
        return RobotsRules(
            parser,
            self._user_agent,
            tuple(dict.fromkeys(value.strip() for value in SITEMAP_LINE.findall(text))),
            max(float(crawl_delay), rate_delay),
        )
