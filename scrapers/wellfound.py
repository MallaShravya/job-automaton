"""Wellfound scraper, reading the page's embedded Apollo state.

Why this source is worth having: Wellfound is the only board here that publishes
**salary and required years up front**, as structured fields rather than prose buried
in a job ad. On 2026-08-20 a manual sweep found otherwise-identical "agentic AI"
titles in India ranging from 3 LPA to 60 LPA. No other source lets you see that
before applying.

Why it parses JSON rather than HTML: every listing page ships a __NEXT_DATA__ script
containing JobListingSearchResult and StartupResult entities. Title, description,
compensation, location, remote config and yearsExperienceMin/Max are all there,
already typed. Scraping the rendered HTML would be both harder and more brittle.

The README previously recorded Wellfound as blocked by bot protection. Re-checked
2026-08-20: plain requests with a browser User-Agent returns 200. If that changes,
this scraper fails soft and the other sources carry on.
"""

import json
import random
import re
import time

import requests

from db import Job
from scrapers.base import BaseScraper

LISTING = "https://wellfound.com/role/l/{slug}/{location}"
JOB_URL = "https://wellfound.com/jobs/{id}-{slug}"

NEXT_DATA = re.compile(
    r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S
)

REQUEST_PAUSE = (1.5, 3.0)
MAX_ATTEMPTS = 3
RETRY_BACKOFF = 4
TIMEOUT = 25
MAX_DESCRIPTION_CHARS = 8000

SIZE_LABELS = {
    "SIZE_1_10": "1-10", "SIZE_11_50": "11-50", "SIZE_51_200": "51-200",
    "SIZE_201_500": "201-500", "SIZE_501_1000": "501-1000",
    "SIZE_1001_5000": "1001-5000", "SIZE_5000_PLUS": "5000+",
}


class WellfoundScraper(BaseScraper):
    name = "wellfound"

    def __init__(self, config: dict):
        source = config.get("sources", {}).get("wellfound", {})
        self.roles = source.get("roles", []) or []
        self.locations = source.get("locations", ["india"]) or ["india"]
        self.max_pages = int(source.get("max_pages", 4))

    def scrape(self) -> list[Job]:
        if not self.roles:
            print("[Wellfound] No roles configured")
            return []

        session = requests.Session()
        session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en-US,en;q=0.9",
        })

        jobs: list[Job] = []
        first = True

        for location in self.locations:
            for role in self.roles:
                for page in range(1, self.max_pages + 1):
                    if not first:
                        time.sleep(random.uniform(*REQUEST_PAUSE))
                    first = False

                    payload = self._fetch(session, role, location, page)
                    if not payload:
                        break

                    found = self._parse(payload)
                    if not found:
                        break
                    jobs.extend(found)

                print(f"[Wellfound] {role} in {location}: {len(jobs)} cumulative")

        seen = set()
        unique = []
        for job in jobs:
            if job.url in seen:
                continue
            seen.add(job.url)
            unique.append(job)

        print(f"[Wellfound] Total unique: {len(unique)} jobs")
        return unique

    def _fetch(self, session, role: str, location: str, page: int):
        url = LISTING.format(slug=role, location=location)
        params = {"page": page} if page > 1 else None

        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                resp = session.get(url, params=params, timeout=TIMEOUT)
                if resp.status_code == 200:
                    m = NEXT_DATA.search(resp.text)
                    if not m:
                        # Layout changed, or we were served an interstitial. Either way
                        # there is nothing to parse; say so rather than failing silently.
                        print(f"[Wellfound] {role}/{location} p{page}: no __NEXT_DATA__")
                        return None
                    return json.loads(m.group(1))
                if resp.status_code != 429 and resp.status_code < 500:
                    print(f"[Wellfound] {role}/{location} p{page}: HTTP {resp.status_code}")
                    return None
            except (requests.RequestException, json.JSONDecodeError) as e:
                if attempt == MAX_ATTEMPTS:
                    print(f"[Wellfound] {role}/{location} p{page}: {type(e).__name__}")
            if attempt < MAX_ATTEMPTS:
                time.sleep(RETRY_BACKOFF * attempt)

        return None

    def _parse(self, payload) -> list[Job]:
        try:
            data = payload["props"]["pageProps"]["apolloState"]["data"]
        except (KeyError, TypeError):
            return []

        # Company names live on StartupResult, which points at its jobs by ref.
        # Invert that into job id -> company so each listing can name its employer.
        company_of = {}
        for key, val in data.items():
            if not key.startswith("StartupResult:") or not isinstance(val, dict):
                continue
            name = val.get("name") or ""
            size = SIZE_LABELS.get(val.get("companySize") or "", "")
            concept = (val.get("highConcept") or "")[:200]
            for ref in val.get("highlightedJobListings") or []:
                jid = (ref or {}).get("__ref", "").split(":")[-1]
                if jid:
                    company_of[jid] = (name, size, concept)

        jobs = []
        for key, j in data.items():
            if not key.startswith("JobListingSearchResult:") or not isinstance(j, dict):
                continue

            jid = str(j.get("id") or key.split(":")[-1])
            title = (j.get("title") or "").strip()
            slug = j.get("slug") or ""
            if not title or not jid:
                continue

            name, size, concept = company_of.get(jid, ("", "", ""))

            locs = j.get("locationNames") or []
            remote_kind = ((j.get("remoteConfig") or {}).get("kind") or "").upper()
            location = ", ".join(locs) if locs else ""
            if j.get("remote") or remote_kind == "REMOTE":
                accepted = j.get("acceptedRemoteLocationNames") or []
                tail = f" ({', '.join(accepted)})" if accepted else ""
                location = (location + " " if location else "") + "Remote" + tail

            # Salary and years are the whole reason for this source, so put them in
            # the description where both the keyword filter and the AI screen read.
            facts = []
            comp = (j.get("compensation") or "").strip()
            if comp:
                facts.append(f"Compensation: {comp}")
            lo, hi = j.get("yearsExperienceMin"), j.get("yearsExperienceMax")
            if lo is not None or hi is not None:
                span = f"{lo or 0}-{hi}" if hi is not None else f"{lo}+"
                facts.append(f"Experience required: {span} years")
            if size:
                facts.append(f"Company size: {size}")
            if j.get("jobType"):
                facts.append(str(j["jobType"]))

            desc = f"{title} at {name or 'Unknown'}"
            desc += f" | {location or 'Unspecified'} | "
            if concept:
                facts.insert(0, concept)
            desc += ". ".join(facts)
            body = (j.get("description") or "").strip()
            if body:
                desc += " | " + re.sub(r"\s+", " ", body)

            jobs.append(Job(
                source=self.name,
                title=title[:200],
                company=(name or "Unknown")[:100],
                url=JOB_URL.format(id=jid, slug=slug),
                description=desc[:MAX_DESCRIPTION_CHARS],
            ))

        return jobs
