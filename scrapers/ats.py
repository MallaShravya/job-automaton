"""Scraper for company applicant-tracking-system job boards.

Why this exists: LinkedIn postings mostly cannot be applied to without driving a
logged-in LinkedIn session, which risks the account. Greenhouse, Lever and Ashby all
publish the same postings through public JSON APIs that link straight to a real
application form. A job found here is a job you can actually apply to.

The APIs also return the full posting body, so nothing needs the second detail fetch
that LinkedIn requires, and the AI screen sees the whole ad on the first pass.
"""

import html
import json
import random
import re
import time
import urllib.parse

import requests

from db import Job
from scrapers.base import BaseScraper

BOARD_APIS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{slug}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true",
}

REQUEST_PAUSE = (0.5, 1.5)   # these APIs are not throttled the way LinkedIn is
MAX_ATTEMPTS = 3
RETRY_BACKOFF = 3            # seconds, multiplied by attempt number
TIMEOUT = 25

# Kept generous because the whole point of this source is that the screen gets the
# real posting. ai_filter truncates to its own limit anyway.
MAX_DESCRIPTION_CHARS = 8000

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _plain(text: str) -> str:
    """HTML or plain text in, one line of readable plain text out."""
    if not text:
        return ""
    return _WS_RE.sub(" ", html.unescape(_TAG_RE.sub(" ", text))).strip()


class ATSScraper(BaseScraper):
    name = "ats"

    def __init__(self, config: dict):
        source = config.get("sources", {}).get("ats", {})
        self.boards = source.get("boards", []) or []

    def scrape(self) -> list[Job]:
        if not self.boards:
            print("[ATS] No boards configured")
            return []

        session = requests.Session()
        session.headers.update({
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "application/json",
        })

        jobs: list[Job] = []
        first = True

        for board in self.boards:
            ats = (board.get("ats") or "").lower()
            slug = board.get("slug") or ""
            company = board.get("company") or slug

            if ats not in BOARD_APIS or not slug:
                print(f"[ATS] Skipping malformed board entry: {board!r}")
                continue

            if not first:
                time.sleep(random.uniform(*REQUEST_PAUSE))
            first = False

            payload = self._fetch(session, ats, slug, company)
            if payload is None:
                continue

            parsed = self._parse(ats, payload, company)
            jobs.extend(parsed)
            print(f"[ATS] {company} ({ats}): {len(parsed)} postings")

        # A company can appear on two boards during an ATS migration — Level AI is
        # live on both Lever and Ashby — so the same role arrives twice.
        seen = set()
        unique = []
        for job in jobs:
            if job.url in seen:
                continue
            seen.add(job.url)
            unique.append(job)

        print(f"[ATS] Total unique: {len(unique)} jobs")
        return unique

    def _fetch(self, session, ats: str, slug: str, company: str):
        url = BOARD_APIS[ats].format(slug=urllib.parse.quote(slug, safe=""))

        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                resp = session.get(url, timeout=TIMEOUT)
                if resp.status_code == 200:
                    return resp.json()
                # A renamed or retired board 404s; retrying will not revive it.
                if resp.status_code != 429 and resp.status_code < 500:
                    print(f"[ATS] {company} ({ats}/{slug}): HTTP {resp.status_code}")
                    return None
                reason = f"HTTP {resp.status_code}"
            except (requests.RequestException, json.JSONDecodeError) as e:
                reason = f"{type(e).__name__}: {e}"

            if attempt < MAX_ATTEMPTS:
                time.sleep(RETRY_BACKOFF * attempt)
            else:
                print(f"[ATS] {company} ({ats}/{slug}): gave up after "
                      f"{MAX_ATTEMPTS} attempts — {reason}")

        return None

    def _parse(self, ats: str, payload, company: str) -> list[Job]:
        handler = {
            "greenhouse": self._parse_greenhouse,
            "lever": self._parse_lever,
            "ashby": self._parse_ashby,
        }[ats]

        jobs = []
        for raw in handler(payload, company):
            title, url, location, body = raw
            if not title or not url:
                continue

            # Location is prepended rather than left to the body: filter.py reads the
            # description for its India/remote gate, and these APIs carry location as
            # a separate field that the posting text often never repeats.
            desc = f"{title} at {company}"
            if location:
                desc += f" | {location}"
            if body:
                desc += f" | {body}"

            jobs.append(Job(
                source=self.name,
                title=title[:200],
                company=company[:100],
                url=url,
                description=desc[:MAX_DESCRIPTION_CHARS],
            ))

        return jobs

    @staticmethod
    def _parse_greenhouse(payload, company):
        for j in (payload or {}).get("jobs", []):
            loc = (j.get("location") or {}).get("name", "")
            yield (j.get("title", ""), j.get("absolute_url", ""), loc,
                   _plain(j.get("content", "")))

    @staticmethod
    def _parse_lever(payload, company):
        for j in payload or []:
            cats = j.get("categories") or {}
            loc = ", ".join(
                str(v) for v in (cats.get("location"), cats.get("commitment"),
                                 cats.get("team"))
                if v
            )
            body = j.get("descriptionPlain") or _plain(j.get("description", ""))
            extra = j.get("additionalPlain") or _plain(j.get("additional", ""))
            # Lever splits the ad: descriptionPlain is the intro, additionalPlain
            # holds requirements. Screening on the intro alone repeats exactly the
            # mistake the LinkedIn card stub caused.
            yield (j.get("text", ""), j.get("hostedUrl", ""), loc,
                   _plain(f"{body} {extra}"))

    @staticmethod
    def _parse_ashby(payload, company):
        for j in (payload or {}).get("jobs", []):
            if j.get("isListed") is False:
                continue
            loc = j.get("location") or ""
            if j.get("isRemote"):
                loc = f"{loc} (Remote)" if loc else "Remote"
            body = j.get("descriptionPlain") or _plain(j.get("descriptionHtml", ""))
            yield (j.get("title", ""), j.get("jobUrl") or j.get("applyUrl", ""),
                   loc, body)
