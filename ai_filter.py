"""AI-powered job screening using Claude Code CLI."""

import json
import subprocess
import time


PROMPT_TEMPLATE = """You are a job screening assistant. Evaluate this job posting for a candidate looking for:
- Roles: software / AI / ML / data / product roles — AI Engineer, ML Engineer, Data
  Scientist, Product Manager, Crypto x AI, and Product Engineer in the SOFTWARE sense.
  "Product Engineer" at a manufacturing, industrial, automotive, plastics or hardware
  company is a mechanical engineering job, NOT this — reject those.
- Location: the candidate is based in India and cannot relocate. Accept a role only if
  it is (a) remote and open to India — worldwide/global/"anywhere", or explicitly
  including India — or (b) based in India, whether on-site, hybrid or remote.
  Reject remote roles fenced to a region that excludes India ("Remote - US only",
  "Remote - EU", "must be in EST"), and reject on-site roles outside India.
- Salary: roughly $50,000 USD/year or more.
- NOT interested in: non-tech roles (sales, marketing, compliance, BD, ops), or posts that
  are not actual job openings (news, promos, price updates, hiring-service ads)

Judge the posting on what it actually states. Do not reject over information that is
simply absent — an unstated salary or unstated location is not a reason to reject. But
DO reject whenever a fact the posting DOES state conflicts with the criteria above.

Job posting:
Title: {title}
Company: {company}
Source: {source}
Description: {description}

Reply with ONLY this JSON, nothing else. State the reason first and let the verdict
follow from it — once you have written the reason, do not argue yourself around to the
opposite conclusion inside it:
{{"reason": "one sentence why", "pass": true/false}}"""


# Each claude call costs ~55s under Task Scheduler, so an unbounded run over a
# large backlog can outlast the scheduled task's time limit and get killed before
# anything is persisted. Cap the work per run; the remainder waits for next time.
MAX_SCREENED_PER_RUN = 50

# A stalled call is usually transient — a throttle or a cold start, not the CLI
# being gone. Retry the job before reporting a failure, so a slow minute doesn't
# spend one of the few errors that trip the abort below.
CLI_ATTEMPTS = 3
CLI_RETRY_BACKOFF_SECONDS = (5, 15)

# Generous: a cold claude start under Task Scheduler measured ~55s, far slower
# than the ~15s it takes from an interactive shell.
CLI_TIMEOUT_SECONDS = 120

# Consecutive *jobs* (each already retried CLI_ATTEMPTS times) that must fail
# before we conclude the CLI is genuinely unreachable and stop screening.
CLI_ABORT_AFTER = 3


def ai_screen_jobs(jobs: list[dict], target_count: int = 15,
                   max_screened: int = MAX_SCREENED_PER_RUN) -> tuple[list[dict], list[dict]]:
    """Screen jobs using Claude CLI until we have target_count passing jobs.

    Returns (passed, rejected). Jobs past the cutoff, and jobs the CLI failed on,
    appear in NEITHER list — they were never judged, so the caller must leave them
    queued rather than treating "not passed" as "rejected".
    """
    passed = []
    rejected = []
    screened = 0
    deferred = 0
    consecutive_errors = 0

    for job in jobs:
        if len(passed) >= target_count or screened >= max_screened:
            break

        screened += 1
        verdict = _screen_one(job)

        if verdict is None:
            # Never fail open — an unscreened job is worse than a late one. Leave
            # it in neither list so it stays queued and gets screened next run.
            consecutive_errors += 1
            deferred += 1
            print(f"  [{screened}] DEFER (cli error): {job['title'][:60]}")
            if consecutive_errors >= CLI_ABORT_AFTER:
                # Stop screening, but keep what we already have. The guard exists
                # to stop UNSCREENED jobs going out; jobs screened before the CLI
                # died are unaffected by it, and discarding them turns a transient
                # stall into a whole missed delivery.
                print(f"[AI] Claude CLI unreachable after {consecutive_errors} "
                      f"consecutive failures — stopping early with what is already "
                      f"screened. Unscreened jobs stay queued for next run.")
                break
            continue

        consecutive_errors = 0
        if verdict.get("pass"):
            passed.append(job)
            print(f"  [{screened}] PASS: {job['title'][:60]} — {verdict.get('reason', '')}")
        else:
            rejected.append(job)
            print(f"  [{screened}] SKIP: {job['title'][:60]} — {verdict.get('reason', '')}")

    # Deferred jobs were attempted but never judged, so they stay queued too —
    # count them alongside the ones past the cutoff.
    queued = len(jobs) - screened + deferred
    print(f"\n[AI] Judged {screened - deferred} jobs, {len(passed)} passed, "
          f"{queued} left queued for next run")
    return passed, rejected


def _extract_verdict(text: str) -> dict | None:
    """Pull the {"pass": ..., "reason": ...} object out of Claude's reply.

    Not a first-brace-to-last-brace slice: Claude sometimes prefixes or follows the
    verdict with prose containing braces, and that span then holds two objects, which
    json.loads rejects with "Extra data". Decode from each "{" instead and take the
    first object that actually carries a verdict.
    """
    decoder = json.JSONDecoder()

    for i, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(text, i)
        except json.JSONDecodeError:
            continue
        # A dict without "pass" is not a verdict. Keep looking, and if none turns
        # up return None so the caller defers the job instead of reading the
        # missing key as a rejection and retiring it unscreened.
        if isinstance(obj, dict) and "pass" in obj:
            return obj

    return None


def _screen_one(job: dict) -> dict | None:
    """Screen a single job using claude CLI. Returns parsed JSON or None on error.

    Retries a failed call before giving up: the failure that matters is "the CLI
    is unreachable", and a single timeout is weak evidence of that.
    """
    prompt = PROMPT_TEMPLATE.format(
        title=job.get("title", ""),
        company=job.get("company", ""),
        source=job.get("source", ""),
        description=job.get("description", "")[:500],
    )

    for attempt in range(CLI_ATTEMPTS):
        verdict = _invoke_claude(prompt)
        if verdict is not None:
            return verdict
        if attempt < CLI_ATTEMPTS - 1:
            backoff = CLI_RETRY_BACKOFF_SECONDS[attempt]
            print(f"  [AI] Retrying in {backoff}s "
                  f"(attempt {attempt + 2}/{CLI_ATTEMPTS})")
            time.sleep(backoff)

    return None


def _invoke_claude(prompt: str) -> dict | None:
    """One claude CLI call. Returns the parsed verdict, or None if it failed."""
    try:
        result = subprocess.run(
            ["claude", "-p", prompt, "--output-format", "json"],
            capture_output=True,
            text=True,
            timeout=CLI_TIMEOUT_SECONDS,
            # Without this the child inherits our stdin. Under Task Scheduler /
            # cron there is no console, so that handle is invalid and claude
            # blocks on it until the timeout fires.
            stdin=subprocess.DEVNULL,
        )

        if result.returncode != 0:
            return None

        # Parse claude's JSON output
        output = result.stdout.strip()
        # claude --output-format json wraps response in a JSON object with a "result" field
        try:
            wrapper = json.loads(output)
            text = wrapper.get("result", output)
        except json.JSONDecodeError:
            text = output

        return _extract_verdict(text)

    except subprocess.TimeoutExpired:
        # str(TimeoutExpired) embeds the whole command, i.e. the entire prompt.
        # With retries that buries the log in duplicate prompt text.
        print(f"  [AI] Error screening: claude timed out after {CLI_TIMEOUT_SECONDS}s")
        return None
    except Exception as e:
        print(f"  [AI] Error screening: {type(e).__name__}: {e}")
        return None
