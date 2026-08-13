"""LinkedIn job scraper using their public jobs guest API."""

import random
import time

import requests
from urllib.parse import quote_plus
from db import Job
from scrapers.base import BaseScraper

# LinkedIn's public job search API (no auth required, used by their job pages)
LINKEDIN_JOBS_API = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"

SEARCH_QUERIES = [
    "AI Engineer",
    "Machine Learning Engineer",
    "Product Engineer",
    "Crypto AI",
    "Data Scientist",
    "LLM Engineer",
]

# An empty location returns US listings almost exclusively, which are unreachable
# for an India-based candidate and waste the AI screen. Search where the jobs can
# actually be taken: India, and remote-flagged roles (f_WT=2 is LinkedIn's
# "Remote" workplace-type filter).
SEARCH_SCOPES = [
    {"label": "india", "location": "India", "extra": {}},
    {"label": "remote", "location": "", "extra": {"f_WT": "2"}},
]

# LinkedIn resets the connection on rapid back-to-back guest requests — a run that
# fires all twelve queries flat out can lose ten of them to ConnectionResetError.
# Space them out and retry, so a throttled query costs a few seconds, not the day's
# entire LinkedIn supply.
REQUEST_PAUSE = (2.0, 4.0)   # random seconds between queries
MAX_ATTEMPTS = 3
RETRY_BACKOFF = 5            # seconds, multiplied by attempt number


class LinkedInScraper(BaseScraper):
    name = "linkedin"

    def scrape(self) -> list[Job]:
        jobs = []
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en-US,en;q=0.9",
        }

        # One session, so the connection is kept alive and reused across queries
        # rather than renegotiated twelve times.
        session = requests.Session()
        session.headers.update(headers)

        first = True
        for scope in SEARCH_SCOPES:
            for query in SEARCH_QUERIES:
                label = f"{query} [{scope['label']}]"
                params = {
                    "keywords": query,
                    "location": scope["location"],
                    "f_TPR": "r604800",  # past week
                    "start": 0,
                    **scope["extra"],
                }

                if not first:
                    time.sleep(random.uniform(*REQUEST_PAUSE))
                first = False

                page_jobs = self._fetch_with_retry(session, params, query, label)
                if page_jobs is not None:
                    jobs.extend(page_jobs)
                    print(f"[LinkedIn] '{label}': found {len(page_jobs)} jobs")

        # Dedup by URL
        seen = set()
        unique = []
        for job in jobs:
            if job.url not in seen:
                seen.add(job.url)
                unique.append(job)

        print(f"[LinkedIn] Total unique: {len(unique)} jobs")
        return unique

    def _fetch_with_retry(self, session, params: dict, query: str,
                          label: str) -> list[Job] | None:
        """Run one search, retrying transient failures. None means the query was lost."""
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                resp = session.get(LINKEDIN_JOBS_API, params=params, timeout=15)

                if resp.status_code == 200:
                    return self._parse_response(resp.text, query)

                # 429 is throttling and 5xx is their side — both worth another go.
                # A 4xx of any other kind is a bad request; retrying won't fix it.
                if resp.status_code != 429 and resp.status_code < 500:
                    print(f"[LinkedIn] '{label}': HTTP {resp.status_code}")
                    return None

                reason = f"HTTP {resp.status_code}"
            except Exception as e:
                reason = str(e)

            if attempt < MAX_ATTEMPTS:
                time.sleep(RETRY_BACKOFF * attempt)
            else:
                print(f"[LinkedIn] '{label}': gave up after {MAX_ATTEMPTS} attempts — {reason}")

        return None

    def _parse_response(self, html: str, query: str) -> list[Job]:
        """Parse LinkedIn's guest API HTML response."""
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "html.parser")
        jobs = []

        for card in soup.select("li"):
            try:
                # Job title
                title_el = card.select_one(".base-search-card__title")
                title = title_el.get_text(strip=True) if title_el else ""

                # Company
                company_el = card.select_one(".base-search-card__subtitle a, .base-search-card__subtitle")
                company = company_el.get_text(strip=True) if company_el else ""

                # URL
                link_el = card.select_one("a.base-card__full-link, a[data-tracking-control-name]")
                url = link_el.get("href", "").split("?")[0] if link_el else ""

                if not title or not url:
                    continue

                # Location as part of description
                loc_el = card.select_one(".job-search-card__location")
                location = loc_el.get_text(strip=True) if loc_el else ""

                desc = f"{title} at {company}"
                if location:
                    desc += f" | {location}"

                jobs.append(Job(
                    source=self.name,
                    title=title[:200],
                    company=company[:100],
                    url=url,
                    description=desc[:2000],
                ))
            except Exception:
                continue

        return jobs
