"""LinkedIn job scraper using their public jobs guest API."""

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

        for scope in SEARCH_SCOPES:
            for query in SEARCH_QUERIES:
                label = f"{query} [{scope['label']}]"
                try:
                    params = {
                        "keywords": query,
                        "location": scope["location"],
                        "f_TPR": "r604800",  # past week
                        "start": 0,
                        **scope["extra"],
                    }

                    resp = requests.get(
                        LINKEDIN_JOBS_API,
                        params=params,
                        headers=headers,
                        timeout=15,
                    )

                    if resp.status_code != 200:
                        print(f"[LinkedIn] '{label}': HTTP {resp.status_code}")
                        continue

                    page_jobs = self._parse_response(resp.text, query)
                    jobs.extend(page_jobs)
                    print(f"[LinkedIn] '{label}': found {len(page_jobs)} jobs")

                except Exception as e:
                    print(f"[LinkedIn] '{label}': error — {e}")

        # Dedup by URL
        seen = set()
        unique = []
        for job in jobs:
            if job.url not in seen:
                seen.add(job.url)
                unique.append(job)

        print(f"[LinkedIn] Total unique: {len(unique)} jobs")
        return unique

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
