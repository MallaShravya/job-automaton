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
    r"new zealand|dubai|uae|israel|brazil|mexico|philippines|vietnam|thailand|"
    r"san francisco|new york|seattle|boston|chicago|austin|denver|atlanta|"
    r"los angeles|london|berlin|amsterdam|paris|dublin|toronto|sydney|"
    r"calgary|vancouver|montreal|ottawa|portland|phoenix|miami|dallas|houston|"
    r"philadelphia|san diego|san jose|redwood city|palo alto|mountain view|"
    r"sunnyvale|santa clara|bellevue|munich|zurich|stockholm|lisbon|madrid|"
    r"barcelona|warsaw|tel aviv|manila|bangkok|melbourne|auckland|"
    # Shorthands these boards actually use in their location field: Composio
    # writes "sf", Arize writes "SoCal", Ashby writes "Remote (US: PST or EST)".
    r"sf|socal|bay area)\b"
    r"|\bus\s*:",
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


_LPA = re.compile(r"₹\s*([\d.]+)\s*L\s*[–-]\s*₹?\s*([\d.]+)\s*L", re.I)
_LPA_ONE = re.compile(r"₹\s*([\d.]+)\s*L(?!\s*[–-])", re.I)


def _top_lpa(text: str) -> float | None:
    """Highest lakhs-per-annum figure a posting quotes, or None if it quotes none.

    Only Wellfound publishes salary as structured text today, so this is mostly a
    Wellfound signal. It matters because that source shows identical agentic titles
    in India spanning 3 LPA to 60 LPA: without reading the number, a role paying a
    fifth of the current salary ranks level with one paying more.
    """
    m = _LPA.search(text)
    if m:
        try:
            return max(float(m.group(1)), float(m.group(2)))
        except ValueError:
            return None
    m = _LPA_ONE.search(text)
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            return None
    return None


def _location_hint(description: str) -> str:
    """The location segment of a description, or "" if it has none.

    Both scrapers build descriptions as "Title at Company | Location | body", so
    the location is the second pipe-delimited field. Reading it separately matters:
    judging location from the whole description means one passing mention of India
    anywhere in an 8000-character job ad — an office list, a customer name, a
    sentence about the market — marks a Redwood City role as Indian. That is
    exactly what happened, and US roles tied with Bengaluru ones at the top.
    """
    parts = description.split("|")
    return parts[1].strip() if len(parts) >= 3 else ""


def _title_tier(title: str, candidates: list[str]) -> str | None:
    """Return "exact" if a title contains one of these role names, "loose" if it
    contains all of its words in any order, else None."""
    for role in candidates:
        if role in title:
            return "exact"
        if all(w in title for w in role.split()):
            return "loose"
    return None


def score_job(job: Job, config: dict) -> float:
    """Score a job 0-100 based on keyword relevance to the config."""
    keywords = config.get("keywords", {})
    roles = [r.lower() for r in keywords.get("roles", [])]
    secondary_roles = [r.lower() for r in keywords.get("secondary_roles", [])]
    bonus = [b.lower() for b in keywords.get("bonus_keywords", [])]
    negative = [n.lower() for n in keywords.get("negative_keywords", [])]
    min_salary = keywords.get("min_salary", 85000)

    title = job.title.lower()
    desc = job.description.lower()
    combined = f"{title} {desc}"

    # Unreachable on-site location is disqualifying, not just low-scoring. Drop it
    # here so the AI screen (~60s per job) is never spent on it. Judged on the
    # location field when there is one, for the reason in _location_hint.
    if not _location_is_reachable(_location_hint(job.description) or combined):
        return 0.0

    score = 0.0

    # Telegram job channels are pre-qualified — base score boost
    if job.source.startswith("telegram:"):
        score += 40

    # Title match, tiered. Agent-centric titles in `roles` outrank the generic
    # AI/ML titles in `secondary_roles`, because a flat +60 for both meant
    # "Machine Learning Engineer" tied with "Agent Engineer" at the top of every
    # digest and the generic ones win on volume. Secondary titles still surface,
    # they just start lower and have to earn the rest from agent keywords.
    hit = _title_tier(title, roles)
    if hit:
        score += 60 if hit == "exact" else 50
    else:
        hit = _title_tier(title, secondary_roles)
        if hit:
            score += 30 if hit == "exact" else 25

    # Description match (up to 25 points). Primary roles only: a generic title is
    # not made relevant by the description repeating that same generic title.
    desc_matches = sum(1 for role in roles if role in desc)
    score += min(desc_matches * 10, 25)

    # Bonus keywords (up to 30 points). Raised from 15 so that agent signals can
    # lift a genuinely agentic role that happens to carry a generic ML title,
    # which is the case worth rescuing.
    bonus_matches = sum(1 for kw in bonus if kw in combined)
    score += min(bonus_matches * 5, 30)

    # Location scoring reads the location field alone where the posting has one,
    # and only falls back to the full text when it does not. See _location_hint.
    where = _location_hint(job.description) or combined

    # Location boost (+15 points) — remote or India-based both qualify
    if _is_remote_global(where) or _is_india_based(where):
        score += 15

    # Demote roles anchored to a named non-India place. Not a rejection:
    # _location_is_reachable deliberately lets "Remote (US)" reach the AI screen
    # rather than guessing from a regex. But screening costs ~55s per job and each
    # run only affords ~50, so a board publishing one role for four countries
    # would otherwise spend the budget on postings that cannot be taken.
    #
    # The title is checked alongside the location because boards encode the country
    # there ("AI Engineer - Canada") while the location field says only "Calgary".
    # The penalty is large on purpose: a US role scores ~130 before clamping, so a
    # smaller one was entirely absorbed by the 100 ceiling and changed no ranking.
    if _NON_INDIA_LOCATION.search(f"{title} {where}") and not _is_india_based(where):
        score -= 60

    # Salary boost (+15 points if meets minimum)
    salary = _extract_salary(combined)
    if salary and salary >= min_salary:
        score += 15

    # Pay floor. A posting whose top-of-band is below what the candidate already earns
    # is a pay cut however good the title, so demote rather than let it tie at 100.
    # Not a rejection: bands are negotiable and some postings understate deliberately.
    min_lpa = keywords.get("min_lpa")
    if min_lpa:
        top = _top_lpa(job.description)
        if top is not None and top < float(min_lpa):
            score -= 45

    # Negative keywords penalize. Matched on word boundaries, not as bare substrings:
    # "intern" is a substring of "internal", so plain containment quietly docked 30
    # points from any posting mentioning internal tools. Keywords containing regex
    # metacharacters ("8+ years") are escaped rather than compiled as patterns.
    for kw in negative:
        if re.search(rf"\b{re.escape(kw)}\b", combined):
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
