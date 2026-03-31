"""Wellfound (formerly AngelList) job scraper using their GraphQL API."""

import requests
from db import Job
from scrapers.base import BaseScraper

GRAPHQL_URL = "https://wellfound.com/graphql"

ROLE_QUERIES = [
    "AI Engineer",
    "Machine Learning Engineer",
    "Data Scientist",
    "Product Manager",
    "Product Engineer",
    "Crypto AI",
]


class WellfoundScraper(BaseScraper):
    name = "wellfound"

    def scrape(self) -> list[Job]:
        jobs = []
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-Requested-With": "XMLHttpRequest",
        }

        for query in ROLE_QUERIES:
            try:
                payload = {
                    "operationName": "SeoLandingPageSearchQuery",
                    "variables": {
                        "query": query,
                        "page": 1,
                    },
                    "query": """
                        query SeoLandingPageSearchQuery($query: String!, $page: Int!) {
                            talent {
                                seoLandingPageJobSearchResults(query: $query, page: $page) {
                                    results {
                                        id
                                        title
                                        slug
                                        description
                                        startup {
                                            name
                                            slug
                                        }
                                    }
                                }
                            }
                        }
                    """,
                }

                resp = requests.post(
                    GRAPHQL_URL, json=payload, headers=headers, timeout=15
                )

                if resp.status_code != 200:
                    print(f"[Wellfound] '{query}': HTTP {resp.status_code}")
                    continue

                data = resp.json()
                results = (
                    data.get("data", {})
                    .get("talent", {})
                    .get("seoLandingPageJobSearchResults", {})
                    .get("results", [])
                )

                for r in results:
                    company_name = r.get("startup", {}).get("name", "")
                    company_slug = r.get("startup", {}).get("slug", "")
                    job_slug = r.get("slug", r.get("id", ""))
                    url = f"https://wellfound.com/company/{company_slug}/jobs/{job_slug}"

                    jobs.append(Job(
                        source=self.name,
                        title=r.get("title", "")[:200],
                        company=company_name[:100],
                        url=url,
                        description=(r.get("description", "") or f"{r.get('title', '')} at {company_name}")[:2000],
                    ))

                print(f"[Wellfound] '{query}': found {len(results)} jobs")

            except Exception as e:
                print(f"[Wellfound] '{query}': error — {e}")

        # Dedup
        seen = set()
        unique = []
        for job in jobs:
            if job.url not in seen:
                seen.add(job.url)
                unique.append(job)

        print(f"[Wellfound] Total unique: {len(unique)} jobs")
        return unique
