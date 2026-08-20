# Job Automaton

**A robot that job-hunts for you while you sleep.**

Every morning it checks job boards, throws out the ones that don't fit what you're
looking for, and sends the good ones to you on Telegram. You wake up to a handful of
relevant jobs on your phone instead of spending an hour scrolling job sites.

It runs on your own computer, it's free, and nobody sees your job search but you.

---

## What you actually get

Once a day, messages like this arrive in your Telegram:

```
🔍 Senior AI Engineer
🏢 Starbridge
📊 Score: 100/100
📌 Source: hackernews
🌍 Remote  💰 $150k+

Starbridge | Senior AI Engineer | Remote | Full-time
We're building an AI platform that turns large-scale public
and enterprise data into reliable sales insights...

✅ Apply  |  🔗 Source
```

You never get the same job twice, even if it's posted in several places.

---

## How it decides what's worth sending

Think of it as three filters, each one stricter than the last:

1. **Gather** — pulls fresh postings from Hacker News' monthly "Who is hiring?" thread,
   LinkedIn, and (optionally) any Telegram job channels you follow.
2. **Score** — a quick keyword pass, 0–100. Does the job title match a role you want?
   Is it remote? Does it mention a salary you'd accept? Anything scoring too low is
   dropped without further thought.
3. **Read it properly** — the survivors get read by Claude, which catches what keywords
   can't. It notices that a "Product Engineer" job at a plastics factory is a mechanical
   engineering role, not a software one. It notices that "Remote (US only)" isn't remote
   if you live elsewhere.

Then the ones that make it through get sent to you. Everything else is remembered so it
never comes back.

---

## What you'll need

| | |
|---|---|
| **Python 3.10+** | [python.org/downloads](https://www.python.org/downloads/) — tick "Add Python to PATH" during install |
| **A Telegram account** | Free, on your phone. This is how the jobs reach you |
| **[Claude Code](https://claude.com/claude-code)** | *Optional.* Powers step 3 above. Without it you still get steps 1–2 |

No API keys, no paid services, no accounts to create beyond Telegram.

---

## Setup

Takes about ten minutes, most of it waiting for things to install.

### 1. Download it

```bash
git clone https://github.com/MallaShravya/job-automaton.git
cd job-automaton
pip install -r requirements.txt
```

### 2. Make yourself a Telegram bot

A "bot" here is just the sender the messages come from. Creating one is a chat conversation:

1. Open Telegram and search for **@BotFather** (it's the official one, with a blue check)
2. Send it `/newbot`
3. It asks for a display name — anything, e.g. `Job Automaton`
4. It asks for a username — must end in `bot`, e.g. `my_job_hunter_bot`
5. It replies with a **token** that looks like `7123456789:AAH...` — copy it

Now tell your new bot you exist, so it's allowed to message you:

6. Search for the username you just picked, open the chat, and send it `hi`

Finally, find your **chat ID** — the address your messages get sent to:

7. Open this in your browser, replacing `<TOKEN>` with the token from step 5:
   ```
   https://api.telegram.org/bot<TOKEN>/getUpdates
   ```
8. In the wall of text, find `"chat":{"id":123456789` — that number is your chat ID

### 3. Fill in your settings

```bash
cp config.example.yaml config.yaml
```

Open `config.yaml` and paste in the two things you just got:

```yaml
telegram:
  bot_token: "7123456789:AAH..."
  chat_id: "123456789"
```

While you're in there, edit the `roles:` list to the jobs *you* want. The defaults are
AI/ML roles — change them to "Frontend Engineer", "UX Designer", whatever fits.

> `config.yaml` holds your private token and is never uploaded to GitHub — it's listed
> in `.gitignore`. Keep it that way, and don't paste your token anywhere public.

### 4. Try it

```bash
python main.py --dry-run
```

This does everything except send messages — results print to your screen instead. Nothing
is saved, so you can run it as many times as you like while tuning your settings.

When it looks right, run it for real:

```bash
python main.py
```

Check your phone.

---

## Making it run every morning

### Windows

```powershell
.\run.ps1 -DryRun        # test it first
```

Then register it to run daily at 9am (edit the path to match where you put it):

```powershell
$action  = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "C:\path\to\job-automaton\run.ps1"'
$trigger = New-ScheduledTaskTrigger -Daily -At 9am
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2)
Register-ScheduledTask -TaskName "JobAutomaton" -Action $action -Trigger $trigger -Settings $settings
```

> `-WakeToRun` wakes a sleeping machine at 9am. Without it you still get the run —
> `-StartWhenAvailable` catches up on the missed trigger — but not until you next
> open the laptop, so the morning digest can land in the evening. Wake timers must
> also be allowed in Windows power settings, and Windows ignores them on battery.

> Keep `-WindowStyle Hidden`. Without it a PowerShell window pops up on your desktop
> while the run works, and closing that window kills the run part-way — you get no
> messages, and the task reports result `0xC000013A`.

To stop it later: `Unregister-ScheduledTask -TaskName "JobAutomaton"`

### macOS / Linux

```bash
./run.sh --dry-run       # test it first
crontab -e
```

Add this line, with your own path:

```
0 9 * * * /path/to/job-automaton/run.sh
```

Either way, output goes to `cron.log` in the project folder, so you can see what happened.

**Note:** your computer has to be on and logged in at that hour. If it's asleep, the run
happens the next time you wake it, not silently never.

---

## Making it yours

Everything lives in `config.yaml`:

| Setting | What it does |
|---|---|
| `roles` | The job titles you're hunting for. The single most important setting |
| `bonus_keywords` | Nice-to-haves that nudge a job's score up |
| `negative_keywords` | Instant turn-offs — "unpaid", "internship", whatever |
| `min_salary` | Jobs advertising less won't get the salary bonus |
| `min_score` | How picky the keyword pass is. Lower = more jobs, more noise |
| `max_notifications` | How many messages per day, max. Default 15 |
| `max_job_age_days` | Drop unsent jobs older than this instead of queueing them. Default 2 |

**On freshness.** A busy day can turn up more matches than `max_notifications` will
send. The surplus is *dropped, not saved* — otherwise the queue grows and each morning's
digest is really last week's leftovers. `max_job_age_days: 2` keeps yesterday's finds
alive so one missed run doesn't cost you a day; use `1` for strictly same-day, or `0` to
turn ageing off and go back to draining a backlog. Dropped jobs stay in the database as
dedup records, so they won't come back as "new" tomorrow.

**One thing that isn't in the config yet:** the instructions given to Claude in step 3
live in `PROMPT_TEMPLATE` at the top of `ai_filter.py`. Out of the box they're written for
someone based in India who wants remote or India-based AI/ML work. If that's not you, edit
that paragraph — it's plain English, so just describe what you're after and what you'd
refuse.

---

## Where the jobs come from

| Source | How | Setup needed |
|---|---|---|
| Company ATS boards | Greenhouse, Lever and Ashby public APIs | List the companies you care about |
| Hacker News | The monthly "Who is hiring?" thread, via a public API | None |
| LinkedIn | Their public job search, no login | None |

| Telegram channels | Reads job channels you already follow | API key from [my.telegram.org](https://my.telegram.org) |
| Wellfound | Their public role listings, no login | List the role slugs you want |

**Start with the ATS boards.** This is the source worth tending. A LinkedIn hit usually
cannot be applied to without driving a logged-in LinkedIn session, which risks your
account; every ATS hit links straight to a real application form. The APIs also return
the full job description, so the screen reads the whole ad rather than a title.

Add a company by putting its board slug in `config.yaml` under `sources.ats.boards`.
The slug is the last part of its careers URL: `job-boards.greenhouse.io/SLUG`,
`jobs.lever.co/SLUG`, or `jobs.ashbyhq.com/SLUG`. If a company's careers page redirects
to one of those three domains, it can be watched. Roughly a dozen companies is enough
to be worth more than any aggregator, because you see a posting the week it goes up.

**Wellfound is the only source that tells you the money.** Every listing page ships a
`__NEXT_DATA__` blob containing salary, required years, location and the full description
as structured fields, so the scraper reads JSON rather than parsing HTML. That matters
more than it sounds: a manual sweep in August 2026 found otherwise-identical "agentic AI"
titles in India ranging from 3 LPA to 60 LPA. Every other board hides that until you are
several rounds into a process. Set `keywords.min_lpa` and anything topping out below it is
demoted rather than left to tie with roles paying five times more.

Add a role by putting its slug under `sources.wellfound.roles`. The slug is the last part
of a Wellfound URL: `wellfound.com/role/l/<slug>/<location>`.

LinkedIn's search endpoint returns job cards only, with no body text. Before step 3
runs, the shortlist is enriched by fetching each posting's full description from
LinkedIn's guest detail endpoint, so Claude can see stated experience requirements and
what the employer actually does rather than judging on the title. This costs one paced
request per shortlisted job and is why a run takes a few minutes longer than it used to.
Postings that fail to fetch keep their card stub and are screened as before.

Telegram channels are off by default. To turn them on, get an API ID and hash from
[my.telegram.org](https://my.telegram.org) → *API development tools*, put them in
`config.yaml`, set `enabled: true`, then run `python list_channels.py` to see which
channels you're in and pick the job ones.

---

## When something goes wrong

**No messages arrived.** Check `cron.log`. If it says jobs were sent, check you didn't
block the bot in Telegram. If nothing was sent, you may simply have no new matches today —
that's normal once the initial backlog clears.

**"No module named yaml".** Dependencies didn't install. Try `python -m pip install -r
requirements.txt`.

**Everything gets rejected.** Your criteria are stricter than the market. Loosen the
`PROMPT_TEMPLATE` paragraph in `ai_filter.py`, or lower `min_score` in `config.yaml`.

**Irrelevant jobs get through.** Usually the opposite fix: make that same paragraph more
specific about what you don't want.

**It's slow.** Normal — Claude reads each job individually and each read takes up to a
minute when run in the background. A morning run of 15–45 minutes is expected. It's a
background job; you don't wait for it.

**Jobs I wanted are gone.** Once a job is sent it's marked seen and never resent. To start
fresh, delete `jobs.db` — the next run will treat everything as new.

---

## What's in the box

```
job-automaton/
├── main.py                  # runs the whole thing
├── filter.py                # the keyword scoring pass
├── ai_filter.py             # the Claude reading pass
├── notifier.py              # sends the Telegram messages
├── db.py                    # remembers what you've already seen
├── list_channels.py         # helper for Telegram channel setup
├── run.ps1 / run.sh         # daily runners for Windows / Mac / Linux
├── config.example.yaml      # copy this to config.yaml
└── scrapers/                # one file per job source
```

---

## Honest limitations

- **LinkedIn scraping is fragile.** It reads a public page that LinkedIn can change or
  rate-limit at any time. When it breaks, the other sources keep working.
- **It only sees three sources.** It's not a replacement for applying directly at
  companies you care about.
- **It never sends a job unscreened.** If Claude is unreachable, jobs wait for the next
  run rather than flooding you with unchecked results.

---

## License

Do whatever you like with it.
