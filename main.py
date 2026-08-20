#!/usr/bin/env python3
"""Job Automaton — discover, filter, and notify about relevant job postings."""

import sys
import yaml
from pathlib import Path

from db import (get_db, insert_job, mark_notified, get_unnotified, expire_stale,
                update_description)
from filter import filter_jobs
from notifier import send_telegram, print_jobs
from scrapers import ALL_SCRAPERS
from scrapers.ats import ATSScraper
from scrapers.linkedin import fetch_descriptions
from scrapers.wellfound import WellfoundScraper
from scrapers.telegram_channels import TelegramChannelScraper
from ai_filter import ai_screen_jobs

CONFIG_PATH = Path(__file__).parent / "config.yaml"

# Windows consoles default to cp1252, which cannot encode the typographic characters
# real job ads are full of: non-breaking hyphens, curly quotes, em dashes. Printing
# one raised UnicodeEncodeError and killed the whole run mid-digest. Job text is
# input, not something to trust, so degrade the display instead of failing.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def load_config() -> dict:
    with open(CONFIG_PATH) as f:
        return yaml.safe_load(f)


def run(dry_run: bool = False):
    config = load_config()
    conn = get_db()

    # 1. Scrape all enabled sources
    all_jobs = []
    source_map = {
        "hackernews": "hn",
        "wellfound": "wellfound",
        "linkedin": "linkedin",
    }

    for scraper_cls in ALL_SCRAPERS:
        scraper = scraper_cls()
        source_key = source_map.get(scraper.name, scraper.name)
        source_config = config.get("sources", {}).get(source_key, {})

        if not source_config.get("enabled", False):
            print(f"[{scraper.name}] Skipped (disabled)")
            continue

        try:
            jobs = scraper.scrape()
            all_jobs.extend(jobs)
        except Exception as e:
            print(f"[{scraper.name}] Error: {e}")

    # ATS boards (needs config for the company list)
    if config.get("sources", {}).get("ats", {}).get("enabled", False):
        try:
            all_jobs.extend(ATSScraper(config).scrape())
        except Exception as e:
            print(f"[ATS] Error: {e}")
    else:
        print("[ATS] Skipped (disabled)")

    # Wellfound (needs config for role slugs). Worth its own block because it is the
    # only source that reports salary and required years as structured fields.
    if config.get("sources", {}).get("wellfound", {}).get("enabled", False):
        try:
            all_jobs.extend(WellfoundScraper(config).scrape())
        except Exception as e:
            print(f"[Wellfound] Error: {e}")
    else:
        print("[Wellfound] Skipped (disabled)")

    # Telegram channels (needs config for API credentials)
    tg_channels_config = config.get("sources", {}).get("telegram_channels", {})
    if tg_channels_config.get("enabled", False):
        try:
            tg_scraper = TelegramChannelScraper(config)
            jobs = tg_scraper.scrape()
            all_jobs.extend(jobs)
        except Exception as e:
            print(f"[telegram] Error: {e}")
    else:
        print("[telegram] Skipped (disabled)")

    print(f"\nTotal scraped: {len(all_jobs)} jobs")

    # 2. Filter by relevance
    matched = filter_jobs(all_jobs, config)
    print(f"Matched after filtering: {len(matched)} jobs")

    # 3. Dedup — insert into DB, only new ones pass through
    new_count = 0
    for job in matched:
        if insert_job(conn, job):
            new_count += 1

    print(f"New (not seen before): {new_count} jobs")

    # 4. Get unnotified jobs and send notifications.
    # Drop anything that has aged out first, so a backlog can never turn the
    # daily digest into a slow drip of week-old postings. Not on a dry run,
    # which must leave the queue exactly as it found it.
    max_age_days = config.get("max_job_age_days", 2)
    if max_age_days and not dry_run:
        expired = expire_stale(conn, max_age_days)
        if expired:
            print(f"Expired {expired} job(s) older than {max_age_days} days")

    unnotified = get_unnotified(conn, max_age_days=max_age_days or None)
    if not unnotified:
        print("No new jobs to notify about.")
        return

    max_notif = config.get("max_notifications", 15)

    # 5. Fetch full posting text for the queue, before the AI screen reads it.
    # LinkedIn's search endpoint returns cards with no body, so without this step
    # the screen judges a posting on its title alone and cannot see a stated
    # experience requirement or what the company actually makes. Done here rather
    # than at scrape time so only the shortlist costs a request each.
    no_ai = "--no-ai" in sys.argv
    if not no_ai:
        screen_budget = min(len(unnotified), max_notif * 3)
        enriched = fetch_descriptions(unnotified, limit=screen_budget)
        if enriched and not dry_run:
            for job in unnotified:
                update_description(conn, job["url_hash"], job["description"])

    # 6. AI screening — only screen what we'd send
    if not no_ai:
        print(f"\n[AI] Screening top candidates to find {max_notif} quality matches...")
        screened, rejected = ai_screen_jobs(unnotified, target_count=max_notif)
        # Retire only the jobs the AI actually looked at and turned down. Anything
        # past the cutoff was never evaluated and stays queued for the next run.
        # Never on a dry run, which must not consume jobs it isn't going to send.
        if not dry_run:
            for job in rejected:
                mark_notified(conn, job["url_hash"])
        unnotified = screened

    if not unnotified:
        print("No jobs passed AI screening.")
        return

    print(f"\nSending {len(unnotified)} notification(s)...")

    if dry_run:
        print_jobs(unnotified)
        return

    tg = config.get("telegram", {})
    bot_token = tg.get("bot_token", "")
    chat_id = tg.get("chat_id", "")

    if bot_token and chat_id:
        sent_hashes = send_telegram(bot_token, chat_id, unnotified, max_notif)
        for h in sent_hashes:
            mark_notified(conn, h)
    else:
        print("\n[!] Telegram not configured. Printing to terminal instead:")
        print_jobs(unnotified)
        for job in unnotified:
            mark_notified(conn, job["url_hash"])

    conn.close()


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    run(dry_run=dry)
