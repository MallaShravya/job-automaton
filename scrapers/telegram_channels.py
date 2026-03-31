"""Telegram channel scraper using Telethon (User API)."""

import asyncio
import re
from datetime import datetime, timedelta, timezone
from telethon import TelegramClient
from telethon.tl.types import MessageEntityUrl, MessageEntityTextUrl
from db import Job
from scrapers.base import BaseScraper

SESSION_FILE = "job_automaton_session"


class TelegramChannelScraper(BaseScraper):
    name = "telegram"

    def __init__(self, config: dict = None):
        self.config = config or {}

    def scrape(self) -> list[Job]:
        return asyncio.run(self._scrape_async())

    async def _scrape_async(self) -> list[Job]:
        tg_config = self.config.get("sources", {}).get("telegram_channels", {})
        api_id = tg_config.get("api_id")
        api_hash = tg_config.get("api_hash")
        channels = tg_config.get("channels", [])
        lookback_hours = tg_config.get("lookback_hours", 24)

        if not api_id or not api_hash:
            print("[Telegram] API credentials not configured")
            return []

        if not channels:
            print("[Telegram] No channels configured")
            return []

        client = TelegramClient(SESSION_FILE, api_id, api_hash)
        await client.start()

        cutoff = datetime.now(timezone.utc) - timedelta(hours=lookback_hours)
        all_jobs = []

        for channel in channels:
            try:
                jobs = await self._scrape_channel(client, channel, cutoff)
                all_jobs.extend(jobs)
                print(f"[Telegram] {channel}: found {len(jobs)} posts")
            except Exception as e:
                print(f"[Telegram] {channel}: error — {e}")

        await client.disconnect()

        # Dedup by URL
        seen = set()
        unique = []
        for job in all_jobs:
            if job.url not in seen:
                seen.add(job.url)
                unique.append(job)

        print(f"[Telegram] Total unique: {len(unique)} posts")
        return unique

    async def _scrape_channel(self, client, channel: str, cutoff: datetime) -> list[Job]:
        jobs = []
        entity = await client.get_entity(channel)

        async for message in client.iter_messages(entity, offset_date=cutoff, reverse=True):
            if not message.text:
                continue

            text = message.text.strip()
            if len(text) < 20:
                continue

            # Extract URLs from the message
            url = self._extract_url(message) or f"https://t.me/{channel.lstrip('@')}/{message.id}"

            # Parse title and company from message text
            title, company = self._parse_posting(text)

            posted_at = message.date.isoformat() if message.date else None

            jobs.append(Job(
                source=f"telegram:{channel.lstrip('@')}",
                title=title[:200],
                company=company[:100],
                url=url,
                description=text[:2000],
                posted_at=posted_at,
            ))

        return jobs

    def _extract_url(self, message) -> str | None:
        """Extract the best application/job URL from a message."""
        candidates = []

        # Collect all URLs from entities
        if message.entities:
            for entity in message.entities:
                if isinstance(entity, MessageEntityTextUrl):
                    url = entity.url
                    if url and self._is_valid_url(url):
                        candidates.append(url)
                elif isinstance(entity, MessageEntityUrl):
                    url = message.text[entity.offset:entity.offset + entity.length]
                    if url and self._is_valid_url(url):
                        if not url.startswith("http"):
                            url = "https://" + url
                        candidates.append(url)

        # Fallback: find URLs in text with regex
        if not candidates:
            urls = re.findall(r'https?://[^\s<>\)]+', message.text)
            candidates = [u for u in urls if self._is_valid_url(u)]

        if not candidates:
            return None

        # Prefer job/apply URLs over generic ones
        job_keywords = ["apply", "job", "career", "lever.co", "greenhouse", "ashby", "workable", "cjl.ist"]
        for url in candidates:
            if any(kw in url.lower() for kw in job_keywords):
                return url

        return candidates[0]

    def _is_valid_url(self, url: str) -> bool:
        """Check if a URL looks valid."""
        if not url:
            return False
        # Filter out broken URLs like "https://t OmniRisk" or "https://ttps://"
        if " " in url:
            return False
        if "ttps://" in url and not url.startswith("http"):
            return False
        if len(url) < 10:
            return False
        return True

    def _parse_posting(self, text: str) -> tuple[str, str]:
        """Extract a title and company from a Telegram job post."""
        lines = text.strip().split("\n")
        first_line = lines[0].strip()

        # Common formats:
        # "Company is hiring: Role"
        # "Role at Company"
        # "Company | Role | Location"
        # "🔥 Role - Company"

        # Clean emojis from first line for parsing
        clean = re.sub(r'[^\w\s|@\-–:,/()]', '', first_line).strip()

        # Try "Company | Role" format
        if "|" in clean:
            parts = [p.strip() for p in clean.split("|")]
            company = parts[0]
            title = parts[1] if len(parts) > 1 else clean
            return title, company

        # Try "Role at Company" format
        at_match = re.search(r'^(.+?)\s+at\s+(.+)$', clean, re.IGNORECASE)
        if at_match:
            return at_match.group(1).strip(), at_match.group(2).strip()

        # Try "Company is hiring: Role"
        hiring_match = re.search(r'^(.+?)\s+is\s+hiring[:\s]+(.+)$', clean, re.IGNORECASE)
        if hiring_match:
            return hiring_match.group(2).strip(), hiring_match.group(1).strip()

        # Try "Role - Company"
        dash_match = re.search(r'^(.+?)\s*[-–]\s*(.+)$', clean)
        if dash_match:
            return dash_match.group(1).strip(), dash_match.group(2).strip()

        # Fallback: first line is title, no company
        title = clean[:200] if clean else "Job Posting"
        return title, ""
