# Job Automaton

Automated job discovery pipeline. Scrapes HN, LinkedIn, and Telegram channels, filters by your target roles using keyword scoring + AI screening (Claude), and sends matches to your Telegram.

## How it works

```
[HN / LinkedIn / Telegram Channels] → Scrapers → Keyword Filter → SQLite Dedup → Claude AI Screen → Telegram Bot Notification
```

- **Keyword filter** scores jobs 0-100 based on role match, remote status, salary, bonus keywords
- **AI screening** uses Claude to verify: correct role, truly global remote, $85k+ USD salary
- **Dedup** ensures you never get the same job twice
- **Telegram bot** sends formatted notifications with apply links

---

## Setup

### 1. Clone and install

```bash
git clone https://github.com/turquoiselake/job-automaton.git
cd job-automaton
pip install -r requirements.txt
```

### 2. Create your Telegram bot (for notifications)

1. Open Telegram and message [@BotFather](https://t.me/BotFather)
2. Send `/newbot`
3. Choose a display name (e.g. "Job Automaton")
4. Choose a username (must end in `bot`, e.g. `my_job_bot`)
5. BotFather gives you a **bot token** — save it (looks like `7123456789:AAH...`)
6. Open a chat with your new bot and send it any message (e.g. "hi")
7. Open this URL in your browser (replace `<TOKEN>` with your bot token):
   ```
   https://api.telegram.org/bot<TOKEN>/getUpdates
   ```
8. In the JSON response, find `"chat":{"id":123456789}` — that number is your **chat ID**

### 3. Configure

```bash
cp config.example.yaml config.yaml
```

Edit `config.yaml` and add:
- Your **bot token** and **chat ID** under `telegram:`
- Customize **roles**, **bonus_keywords**, **negative_keywords** to match your job search
- Adjust **min_score** (default 30) and **min_salary** (default 85000)

### 4. (Optional) Set up Telegram channel monitoring

This lets the bot scrape job postings from Telegram channels you're subscribed to.

1. Go to [https://my.telegram.org](https://my.telegram.org) and log in
2. Click **API development tools**
3. Create an app (any short name, platform: Desktop)
4. Copy your **API ID** (a number) and **API Hash** (a hex string)
5. Add them to `config.yaml` under `sources.telegram_channels`
6. Set `enabled: true`
7. Run the channel discovery script:
   ```bash
   python list_channels.py
   ```
   It will ask for your phone number + Telegram code (one-time login). Then it lists all your channels — add the job-related ones to `config.yaml`.

### 5. (Optional) AI screening with Claude

If you have [Claude Code](https://claude.ai/claude-code) installed, the pipeline uses `claude -p` to intelligently screen each job for:
- Role relevance
- Global remote (not US-only)
- Salary >= $85k USD
- Filters out non-job posts (news, promos, price updates)

No API key needed — works with your Claude Code login. To skip AI screening:
```bash
python main.py --no-ai
```

---

## Usage

### Run manually
```bash
python main.py              # Full pipeline: scrape + filter + AI screen + notify
python main.py --dry-run    # Print results to terminal, don't send Telegram
python main.py --no-ai      # Skip AI screening, use keyword filter only
```

### Run daily via cron
```bash
crontab -e
```
Add:
```
0 9 * * * /path/to/job-automaton/run.sh
```

Edit `run.sh` to point to your Python path.

---

## Sources

| Source | Method | Auth needed |
|--------|--------|-------------|
| Hacker News | Algolia API (public) | None |
| LinkedIn | Public guest jobs API | None |
| Telegram channels | Telethon (user API) | API ID + Hash from my.telegram.org |
| Wellfound | Disabled (403 blocked) | — |

---

## Project structure

```
job-automaton/
├── config.example.yaml      # Template config — copy to config.yaml
├── config.yaml              # Your config (gitignored)
├── main.py                  # Orchestrator
├── filter.py                # Keyword scoring + remote/salary detection
├── ai_filter.py             # Claude AI screening
├── notifier.py              # Telegram bot notifications
├── db.py                    # SQLite storage + dedup
├── list_channels.py         # Discover your Telegram channels
├── run.sh                   # Cron runner script
├── scrapers/
│   ├── base.py              # Scraper interface
│   ├── hn.py                # Hacker News
│   ├── linkedin.py          # LinkedIn
│   ├── wellfound.py         # Wellfound (disabled)
│   └── telegram_channels.py # Telegram channel monitor
├── requirements.txt
└── README.md
```

---

## Customization

- **Add roles**: Edit `keywords.roles` in `config.yaml`
- **Change salary threshold**: Edit `keywords.min_salary`
- **Add Telegram channels**: Add `@channelname` entries under `sources.telegram_channels.channels`
- **More notifications**: Increase `max_notifications` (default 15)
- **Scoring weights**: Edit `filter.py` — boost values for title match, remote, salary, etc.
