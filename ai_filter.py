"""AI-powered job screening using Claude Code CLI."""

import json
import subprocess
import time


PROMPT_TEMPLATE = """You are a job screening assistant. Evaluate this job posting for a
candidate with roughly 3.5 years of experience building LLM agent systems: agent memory
architecture, retrieval and RAG, agent evaluation frameworks, and orchestration with
Google's ADK. Background is Python, GCP, and computer vision. Based in Hyderabad, willing
to relocate anywhere in India.

The target is AGENT ENGINEERING specifically, not machine learning in general. Apply that
preference strictly: it is better to return nothing today than to pass a generic ML role.

ACCEPT:
- Agent and LLM engineering: agent runtimes, orchestration, tool and function calling,
  prompt systems, RAG and retrieval, agent memory, agent evaluation and observability.
- Applied AI or GenAI engineering where LLMs are the system being built, and where the
  posting describes agentic behaviour: multi-step reasoning, tool use, planning, autonomy,
  or an assistant acting on a user's behalf.
- A role titled "Machine Learning Engineer" ONLY when the body clearly describes LLM or
  agent work. The title alone is not enough.

REJECT as not agent work, even though they are legitimate AI jobs:
- Classical or traditional ML: predictive modelling, forecasting, recommendation systems,
  time series, tabular data science, feature engineering as the main job.
- Specialisms that are not agents: computer vision, 3D perception, robotics, speech and
  ASR, MLOps and model-serving infrastructure, data engineering and pipelines.
- Postings where the AI content is generic boilerplate with no mention of LLMs, agents,
  RAG, or orchestration anywhere in the body.

REJECT:
- Any posting whose stated minimum experience is more than 5 years. A posting asking for
  "6 to 7 years" is a reject even if everything else fits. Treat a stated range as its
  lower bound. Say nothing about experience if the posting states none.
- Mechanical, industrial, civil, chemical, or hardware engineering. Job titles in these
  fields reuse our vocabulary: "Product Engineer", "Systems Engineer", "Applications
  Engineer" and "Design Engineer" at a manufacturing, mineral processing, automotive,
  semiconductor, plastics, or industrial company are NOT software roles. If the employer
  makes physical goods and the role is not clearly about software, reject it.
- Customer-facing delivery roles: Forward Deployed Engineer, Solutions Engineer, Sales
  Engineer, Implementation Consultant, Pre-Sales. These are a deliberate exclusion, not
  an oversight, even when the posting mentions LLMs and agents.
- Management: Engineering Manager, Director, Head of, VP, Principal, Staff and above.
- Roles where AI appears only as a tool the team uses (for example "uses Copilot to code
  faster") rather than as the system being built. Low-code and no-code workflow
  configuration is not agent engineering.
- Non-technical roles (sales, marketing, compliance, BD, ops), and posts that are not
  actual job openings (news, promos, price updates, hiring-service ads).

LOCATION: accept only if the role is (a) remote and open to India, meaning worldwide,
global, "anywhere", or explicitly including India, or (b) located in India, whether
on-site, hybrid or remote. Any Indian city is acceptable. Reject remote roles fenced to a
region that excludes India ("Remote - US only", "Remote - EU", "must be in EST"), and
reject on-site roles outside India.

Judge the posting on what it actually states. Do not reject over information that is
simply absent: an unstated salary, location, or experience requirement is not a reason to
reject. But DO reject whenever a fact the posting DOES state conflicts with the criteria
above.

Job posting:
Title: {title}
Company: {company}
Source: {source}
Description: {description}

Reply with ONLY this JSON, nothing else. State the reason first and let the verdict
follow from it — once you have written the reason, do not argue yourself around to the
opposite conclusion inside it:
{{"reason": "one sentence why", "pass": true/false}}"""


# How much posting text the screen actually sees. This was 500, which predates
# postings having real bodies: the stated experience requirement, the location, and
# what the employer makes usually sit in the back half of a job ad, so a 500-char
# head showed the screen the marketing blurb and nothing it needed to judge on.
# Welldoc's "6 to 7 years" sits near char 2000 of a 3300-char posting.
DESCRIPTION_CHARS = 4000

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
        description=job.get("description", "")[:DESCRIPTION_CHARS],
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
