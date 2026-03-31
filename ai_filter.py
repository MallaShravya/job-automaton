"""AI-powered job screening using Claude Code CLI."""

import json
import subprocess


PROMPT_TEMPLATE = """You are a job screening assistant. Evaluate this job posting for a candidate looking for:
- Roles: AI Engineer, ML Engineer, Data Scientist, Product Engineer, Product Manager, Crypto x AI
- Must be: Global remote (NOT restricted to US/specific country only)
- Minimum salary: $85,000 USD/year
- NOT interested in: non-tech roles (sales, marketing, compliance, BD, ops), US-only remote

Job posting:
Title: {title}
Company: {company}
Source: {source}
Description: {description}

Reply with ONLY this JSON, nothing else:
{{"pass": true/false, "reason": "one sentence why"}}"""


def ai_screen_jobs(jobs: list[dict], target_count: int = 15) -> list[dict]:
    """Screen jobs using Claude CLI until we have target_count passing jobs."""
    passed = []
    screened = 0

    for job in jobs:
        if len(passed) >= target_count:
            break

        screened += 1
        verdict = _screen_one(job)

        if verdict is None:
            # If CLI fails, let it through (fail open)
            passed.append(job)
            print(f"  [{screened}] PASS (cli error, fail open): {job['title'][:60]}")
        elif verdict.get("pass"):
            passed.append(job)
            print(f"  [{screened}] PASS: {job['title'][:60]} — {verdict.get('reason', '')}")
        else:
            print(f"  [{screened}] SKIP: {job['title'][:60]} — {verdict.get('reason', '')}")

    print(f"\n[AI] Screened {screened} jobs, {len(passed)} passed")
    return passed


def _screen_one(job: dict) -> dict | None:
    """Screen a single job using claude CLI. Returns parsed JSON or None on error."""
    prompt = PROMPT_TEMPLATE.format(
        title=job.get("title", ""),
        company=job.get("company", ""),
        source=job.get("source", ""),
        description=job.get("description", "")[:500],
    )

    try:
        result = subprocess.run(
            ["claude", "-p", prompt, "--output-format", "json"],
            capture_output=True,
            text=True,
            timeout=30,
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

        # Extract the JSON verdict from Claude's response
        # Find the JSON object in the text
        start = text.find("{")
        end = text.rfind("}") + 1
        if start >= 0 and end > start:
            return json.loads(text[start:end])

        return None

    except (subprocess.TimeoutExpired, Exception) as e:
        print(f"  [AI] Error screening: {e}")
        return None
