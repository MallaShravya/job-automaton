"""Hacker News 'Who is Hiring?' scraper using the Algolia API."""

import re
import requests
from datetime import datetime
from html import unescape
from db import Job
from scrapers.base import BaseScraper

HN_ALGOLIA_API = "https://hn.algolia.com/api/v1"


class HNScraper(BaseScraper):
    name = "hackernews"

    def scrape(self) -> list[Job]:
        # Find the latest "Who is hiring?" thread
        thread_id = self._find_latest_thread()
        if not thread_id:
            print("[HN] Could not find a 'Who is hiring?' thread")
            return []

        print(f"[HN] Found thread {thread_id}, fetching comments...")
        comments = self._get_comments(thread_id)
        print(f"[HN] Got {len(comments)} top-level comments")

        jobs = []
        for comment in comments:
            job = self._parse_comment(comment)
            if job:
                jobs.append(job)

        print(f"[HN] Parsed {len(jobs)} job postings")
        return jobs

    def _find_latest_thread(self) -> str | None:
        """Find the most recent 'Who is hiring?' thread by whoishiring."""
        # search_by_date, not search — /search ranks by relevance and returns a
        # 2020 thread ("Who is hiring right now?") ahead of the current month's.
        resp = requests.get(
            f"{HN_ALGOLIA_API}/search_by_date",
            params={
                "query": "\"Ask HN: Who is hiring?\"",
                "tags": "story,author_whoishiring",
                "hitsPerPage": 1,
            },
            timeout=15,
        )
        resp.raise_for_status()
        hits = resp.json().get("hits", [])
        if hits:
            return hits[0]["objectID"]
        return None

    def _get_comments(self, thread_id: str) -> list[dict]:
        """Get all top-level comments from a thread."""
        resp = requests.get(
            f"{HN_ALGOLIA_API}/items/{thread_id}",
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("children", [])

    def _parse_comment(self, comment: dict) -> Job | None:
        """Parse a HN comment into a Job, extracting company and title."""
        text = comment.get("text", "")
        if not text:
            return None

        # HN hiring comments typically start with "Company | Role | Location | ..."
        # The API returns HTML: paragraphs are <p>, entities are escaped. Turn the
        # paragraph breaks into newlines first so the header stays its own line,
        # then strip remaining tags, then unescape (in that order, so entities
        # like &lt;b&gt; can't become tags after stripping).
        text = re.sub(r"<\s*/?\s*(p|br)\s*/?\s*>", "\n", text, flags=re.IGNORECASE)
        clean = re.sub(r"<[^>]+>", " ", text)
        clean = unescape(clean)
        clean = re.sub(r"[ \t]+", " ", clean).strip()

        if not clean:
            return None

        # Extract first line as the header
        first_line = clean.split("\n")[0].strip()

        # Try to parse "Company | Role | ..." format
        parts = [p.strip() for p in first_line.split("|")]
        company = parts[0] if len(parts) >= 1 else "Unknown"
        title = parts[1] if len(parts) >= 2 else first_line

        # Build URL to the comment
        comment_id = comment.get("id", "")
        url = f"https://news.ycombinator.com/item?id={comment_id}"

        posted_at = comment.get("created_at", "")

        return Job(
            source=self.name,
            title=title[:200],
            company=company[:100],
            url=url,
            description=clean[:2000],
            posted_at=posted_at,
        )
