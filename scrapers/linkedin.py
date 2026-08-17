"""LinkedIn job scraper using their public jobs guest API."""

import random
import re
import time

import requests
from urllib.parse import quote_plus
from db import Job
from scrapers.base import BaseScraper

# LinkedIn's public job search API (no auth required, used by their job pages)
LINKEDIN_JOBS_API = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"

# The search endpoint returns cards only: title, company, location, no body text.
# This second guest endpoint returns the actual posting, keyed by the numeric job
# id at the end of the job URL.
LINKEDIN_JOB_DETAIL_API = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}"

# Enrichment pacing. The detail endpoint throttles harder than search: a bare
# back-to-back request pair reliably draws ConnectionResetError, so reuse one
# session and space the calls out.
DETAIL_PAUSE = (2.0, 4.0)
DETAIL_ATTEMPTS = 3
DETAIL_BACKOFF = 4          # seconds, multiplied by attempt number
DETAIL_TIMEOUT = 20

# A card-derived description is "Title at Company | Location" and runs well under
# this. Anything longer already has real text and is left alone.
STUB_DESCRIPTION_CHARS = 300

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


_JOB_ID_RE = re.compile(r"(\d{6,})(?:/)?$")


def _job_id_from_url(url: str) -> str | None:
    """Pull the numeric posting id off a LinkedIn job URL.

    URLs look like .../jobs/view/ai-engineer-at-welldoc-4372790022 — the id is the
    trailing digit run, and the slug before it is not stable enough to parse.
    """
    match = _JOB_ID_RE.search((url or "").split("?")[0].rstrip("/"))
    return match.group(1) if match else None


def _parse_detail(html: str) -> str:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    el = soup.select_one(".description__text, .show-more-less-html__markup")
    if not el:
        return ""
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True))


def fetch_descriptions(jobs: list[dict], limit: int) -> int:
    """Fill in real posting text for LinkedIn jobs that only have a card stub.

    The search endpoint gives no body text, so without this the AI screen judges a
    posting on its title alone: it cannot see that a role wants 6 to 7 years, or
    that "Product Engineer" is a mineral-processing job. Mutates each dict in place
    and returns how many were enriched.

    Fails soft in every direction. A posting we cannot fetch keeps its stub and gets
    screened on the title as before, which is no worse than the previous behaviour.
    """
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-US,en;q=0.9",
    })

    enriched = 0
    attempted = 0

    for job in jobs:
        if attempted >= limit:
            break
        if job.get("source") != "linkedin":
            continue
        if len(job.get("description") or "") > STUB_DESCRIPTION_CHARS:
            continue

        job_id = _job_id_from_url(job.get("url", ""))
        if not job_id:
            continue

        if attempted:
            time.sleep(random.uniform(*DETAIL_PAUSE))
        attempted += 1

        text = _fetch_one(session, job_id)
        if not text:
            continue

        # Keep the stub in front: it carries the location, which the posting body
        # often omits, and the location gate downstream reads the description.
        job["description"] = f"{job['description']} | {text}"[:6000]
        enriched += 1

    if attempted:
        print(f"[LinkedIn] Fetched full text for {enriched}/{attempted} postings")
    return enriched


def _fetch_one(session, job_id: str) -> str:
    for attempt in range(1, DETAIL_ATTEMPTS + 1):
        try:
            resp = session.get(
                LINKEDIN_JOB_DETAIL_API.format(job_id=job_id),
                timeout=DETAIL_TIMEOUT,
            )
            if resp.status_code == 200:
                return _parse_detail(resp.text)
            # 404 means the posting is gone; retrying cannot bring it back.
            if resp.status_code != 429 and resp.status_code < 500:
                return ""
        except Exception:
            pass

        if attempt < DETAIL_ATTEMPTS:
            time.sleep(DETAIL_BACKOFF * attempt)

    return ""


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
