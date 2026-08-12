"""Filter and score job postings based on keyword relevance."""

import re
from db import Job


def _extract_salary(text: str) -> int | None:
    """Try to extract annual salary in USD from text. Returns None if not found."""
    text_lower = text.lower()

    # Skip if explicitly non-USD currency mentioned near a dollar amount
    non_usd = ["aud", "cad", "sgd", "hkd", "nzd", "a$", "c$", "s$",
               "€", "euro", "£", "gbp", "₹", "inr", "¥", "jpy", "cny"]
    # Check if text mentions USD explicitly — that's a strong signal
    is_explicit_usd = bool(re.search(r'\busd\b', text_lower))

    # Match salary patterns with $ symbol
    patterns = [
        r'\$(\d{2,3})\s*k?\s*[-–]\s*\$?(\d{2,3})\s*k',  # $150k-$200k range
        r'(\d{2,3})\s*k\s*[-–]\s*\$?(\d{2,3})\s*k',      # 150k-200k range
        r'\$(\d{2,3})\s*k',                                # $150k
        r'\$(\d{2,3}),?000',                               # $150,000
    ]

    # Also match "USD 150k" or "150k USD" patterns
    usd_patterns = [
        r'usd\s*(\d{2,3})\s*k',          # USD 150k
        r'(\d{2,3})\s*k\s*usd',          # 150k USD
        r'usd\s*(\d{2,3}),?000',         # USD 150,000
        r'(\d{2,3}),?000\s*usd',         # 150,000 USD
    ]

    for pattern in usd_patterns:
        match = re.search(pattern, text_lower)
        if match:
            nums = [int(g) for g in match.groups() if g]
            highest = max(nums)
            return highest * 1000 if highest < 1000 else highest

    for pattern in patterns:
        match = re.search(pattern, text_lower)
        if match:
            # If a non-USD currency is mentioned nearby, skip
            match_start = max(0, match.start() - 30)
            match_end = min(len(text_lower), match.end() + 30)
            context = text_lower[match_start:match_end]
            if any(curr in context for curr in non_usd) and not is_explicit_usd:
                continue

            nums = [int(g) for g in match.groups() if g]
            highest = max(nums)
            return highest * 1000 if highest < 1000 else highest

    return None


def _is_remote_global(text: str) -> bool:
    """Check if the job is remote/global."""
    remote_patterns = [
        r'\bremote\b', r'\bglobal\b', r'\bworldwide\b', r'\banywhere\b',
        r'\bfully remote\b', r'\b100% remote\b', r'\bwork from anywhere\b',
        r'\bremote[\s-]*(first|friendly|ok|okay)\b',
    ]
    for pattern in remote_patterns:
        if re.search(pattern, text, re.IGNORECASE):
            return True
    return False


def _is_india_based(text: str) -> bool:
    """Check if the job is on-site/hybrid in India — as acceptable as remote here."""
    india_patterns = [
        r'\bindia\b', r'\bbengaluru\b', r'\bbangalore\b', r'\bhyderabad\b',
        r'\bmumbai\b', r'\bnew delhi\b', r'\bdelhi\b', r'\bgurgaon\b',
        r'\bgurugram\b', r'\bnoida\b', r'\bpune\b', r'\bchennai\b',
        r'\bkolkata\b', r'\bahmedabad\b',
    ]
    for pattern in india_patterns:
        if re.search(pattern, text, re.IGNORECASE):
            return True
    return False


# US state codes as they appear in "Detroit, MI" style location strings, plus
# common non-India places. Used only to reject — never to accept — so a miss here
# just means the AI screen makes the call instead.
_US_STATES = ("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN "
              "MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA "
              "WA WV WI WY DC").split()

_NON_INDIA_LOCATION = re.compile(
    r",\s*(?:" + "|".join(_US_STATES) + r")\b"
    r"|\b(?:united states|u\.?s\.?a\.?|canada|united kingdom|england|ireland|"
    r"germany|france|spain|netherlands|poland|singapore|japan|australia|"
    r"new zealand|dubai|uae|israel|brazil|mexico|"
    r"san francisco|new york|seattle|boston|chicago|austin|denver|atlanta|"
    r"los angeles|london|berlin|amsterdam|paris|dublin|toronto|sydney)\b",
    re.IGNORECASE,
)


def _location_is_reachable(text: str) -> bool:
    """Cheap location gate, applied before the expensive AI screen.

    The candidate is in India, so an on-site role elsewhere is unreachable. Order
    matters: check remote and India FIRST, so "Remote (US)" or "Pune, IN" are not
    thrown out by the non-India pattern. A posting that states no location at all
    is kept — absence of information is not a mismatch.
    """
    if _is_remote_global(text) or _is_india_based(text):
        return True
    return not _NON_INDIA_LOCATION.search(text)


def score_job(job: Job, config: dict) -> float:
    """Score a job 0-100 based on keyword relevance to the config."""
    keywords = config.get("keywords", {})
    roles = [r.lower() for r in keywords.get("roles", [])]
    bonus = [b.lower() for b in keywords.get("bonus_keywords", [])]
    negative = [n.lower() for n in keywords.get("negative_keywords", [])]
    min_salary = keywords.get("min_salary", 85000)

    title = job.title.lower()
    desc = job.description.lower()
    combined = f"{title} {desc}"

    # Unreachable on-site location is disqualifying, not just low-scoring. Drop it
    # here so the AI screen (~60s per job) is never spent on it.
    if not _location_is_reachable(combined):
        return 0.0

    score = 0.0

    # Telegram job channels are pre-qualified — base score boost
    if job.source.startswith("telegram:"):
        score += 40

    # Title match is high value (up to 60 points)
    for role in roles:
        if role in title:
            score += 60
            break
        # Partial match in title
        role_words = role.split()
        if all(w in title for w in role_words):
            score += 50
            break

    # Description match (up to 25 points)
    desc_matches = sum(1 for role in roles if role in desc)
    score += min(desc_matches * 10, 25)

    # Bonus keywords (up to 15 points)
    bonus_matches = sum(1 for kw in bonus if kw in combined)
    score += min(bonus_matches * 5, 15)

    # Location boost (+15 points) — remote or India-based both qualify
    if _is_remote_global(combined) or _is_india_based(combined):
        score += 15

    # Salary boost (+15 points if meets minimum)
    salary = _extract_salary(combined)
    if salary and salary >= min_salary:
        score += 15

    # Negative keywords penalize
    for kw in negative:
        if kw in combined:
            score -= 30

    return max(0, min(100, score))


def filter_jobs(jobs: list[Job], config: dict) -> list[Job]:
    """Score and filter jobs, returning only those above threshold."""
    min_score = config.get("min_score", 30)
    scored = []

    for job in jobs:
        job.score = score_job(job, config)
        if job.score >= min_score:
            scored.append(job)

    scored.sort(key=lambda j: j.score, reverse=True)
    return scored
