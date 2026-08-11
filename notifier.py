"""Send job notifications via Telegram bot."""

import re
import time
import requests
from html import escape


TELEGRAM_API = "https://api.telegram.org"

# Telegram throttles to roughly one message per second per chat. Sending a burst
# gets connections reset, so pace the sends and retry the ones that still fail.
SEND_INTERVAL = 1.1
MAX_ATTEMPTS = 3


def send_telegram(bot_token: str, chat_id: str, jobs: list[dict], max_per_run: int = 15):
    """Send job notifications as Telegram messages."""
    if not bot_token or not chat_id:
        print("[Telegram] Bot token or chat_id not configured — skipping notifications")
        print(f"[Telegram] Would have sent {len(jobs)} job(s)")
        return []

    sent_hashes = []

    for i, job in enumerate(jobs[:max_per_run]):
        if i:
            time.sleep(SEND_INTERVAL)
        text = format_job_message(job)

        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                resp = requests.post(
                    f"{TELEGRAM_API}/bot{bot_token}/sendMessage",
                    json={
                        "chat_id": chat_id,
                        "text": text,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": False,
                    },
                    timeout=10,
                )
                if resp.status_code == 200:
                    sent_hashes.append(job["url_hash"])
                    break

                # 429 tells us exactly how long to wait; anything else back off
                if resp.status_code == 429:
                    wait = resp.json().get("parameters", {}).get("retry_after", 5)
                else:
                    print(f"[Telegram] Failed to send: {resp.status_code} {resp.text}")
                    if resp.status_code < 500:
                        break  # malformed request — retrying won't help
                    wait = attempt * 2
            except Exception as e:
                print(f"[Telegram] Error sending message (attempt {attempt}): {e}")
                wait = attempt * 2

            if attempt < MAX_ATTEMPTS:
                time.sleep(wait)

    print(f"[Telegram] Sent {len(sent_hashes)}/{len(jobs)} notifications")
    return sent_hashes


def format_job_message(job: dict) -> str:
    """Format a job dict into a Telegram HTML message."""
    title = escape(job.get("title", "Unknown Role"))
    company = escape(job.get("company", "Unknown"))
    source = escape(job.get("source", ""))
    url = job.get("url", "")
    score = job.get("score", 0)
    desc_raw = job.get("description", "")

    # Try to find an apply/job link in the description
    apply_url = _extract_apply_url(desc_raw, url)

    # Truncate description for Telegram
    desc = desc_raw if len(desc_raw) <= 300 else desc_raw[:300] + "..."
    desc = escape(desc)

    # Add tags for remote and salary
    tags = []
    desc_lower = desc_raw.lower()
    if re.search(r'\b(remote|global|worldwide|anywhere)\b', desc_lower):
        tags.append("🌍 Remote")
    salary_match = re.search(r'\$(\d{2,3})\s*k', desc_lower, re.IGNORECASE)
    if salary_match:
        tags.append(f"💰 ${salary_match.group(1)}k+")
    tag_line = "  ".join(tags)

    msg = f"🔍 <b>{title}</b>\n🏢 {company}\n📊 Score: {score:.0f}/100\n📌 Source: {source}\n"
    if tag_line:
        msg += f"{tag_line}\n"
    msg += f"\n{desc}\n\n"

    if apply_url and apply_url != url:
        msg += f"✅ <a href=\"{apply_url}\">Apply</a>  |  🔗 <a href=\"{url}\">Source</a>"
    elif apply_url:
        msg += f"✅ <a href=\"{apply_url}\">Apply</a>"
    else:
        msg += f"🔗 <a href=\"{url}\">View posting</a>"

    return msg


APPLY_DOMAINS = [
    "lever.co", "greenhouse.io", "ashbyhq.com", "workable.com",
    "jobs.lever.co", "boards.greenhouse.io", "apply", "careers",
    "cjl.ist", "wellfound.com", "linkedin.com/jobs", "talentweb3.co/job",
    "jobstash.xyz", "degencryptojobs.com/jobs", "recruiterflow.com",
]


def _extract_apply_url(description: str, main_url: str) -> str | None:
    """Find the best apply URL from the description or fall back to main URL."""
    # Check if main URL is already an apply link
    if main_url and any(domain in main_url.lower() for domain in APPLY_DOMAINS):
        return main_url

    # Search description for apply URLs
    urls = re.findall(r'https?://[^\s<>\)\]]+', description)
    for url in urls:
        if any(domain in url.lower() for domain in APPLY_DOMAINS):
            return url

    # Fall back to main URL
    return main_url


def print_jobs(jobs: list[dict]):
    """Print jobs to terminal (fallback when Telegram is not configured)."""
    for i, job in enumerate(jobs, 1):
        print(f"\n{'='*60}")
        print(f"#{i} [{job['source']}] Score: {job['score']:.0f}")
        print(f"  {job['title']} @ {job['company']}")
        print(f"  {job['url']}")
        desc = job.get("description", "")[:200]
        if desc:
            print(f"  {desc}...")
