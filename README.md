# telegram-channel-scraper

Posts from any **public Telegram channel** as clean JSON. No Telegram account, no phone number, no API keys: it reads the public web preview at `t.me/s/<channel>`.

- **Scrape**: newest posts first, as many as you ask for, from one channel or a list.
- **Search**: only posts that match a keyword, using Telegram's own in-channel search.
- **Monitor**: remembers where the previous run stopped and returns **only new posts**, which makes scheduled keyword alerts simple.

Packaged as an [Apify Actor](https://docs.apify.com/platform/actors), and it runs the same way on your own machine.

## Run locally

```bash
pip install -r requirements.txt
mkdir -p storage/key_value_stores/default
echo '{"channels": ["telegram"], "maxMessagesPerChannel": 20}' > storage/key_value_stores/default/INPUT.json
python -m src
```

Results appear as one JSON file per post in `storage/datasets/default/`.

## Use the parser on its own

`src/tg.py` has no Apify dependency:

```python
import httpx
from src import tg

html = httpx.get(tg.page_url("telegram", query="premium")).text
page = tg.parse_page(html, "telegram")
for post in page["messages"]:
    print(post["date"], post["views"], post["url"])
```

## Tests

```bash
pip install pytest
python -m pytest -q
```

Five tests run the parser against saved copies of two public channel pages in `tests/fixtures/`, so they need no network.

## What you get for every post

| Field | Example |
|---|---|
| `channel`, `messageId`, `url` | `telegram`, `460`, `https://t.me/telegram/460` |
| `date` | `2026-08-26T19:12:34+00:00` |
| `text` | full post text with line breaks |
| `views` | `3160000` (parsed from `3.16M`) |
| `reactions` | `[{"emoji": "👍", "count": 1200}, {"emoji": "stars", "count": 4250}]`; custom emoji come with `customEmojiId` |
| `links`, `hashtags`, `mentions` | extracted from the text |
| `photos`, `videos`, `documents` | media URLs, thumbnails, durations, file names |
| `linkPreview` | site name, title, description, image |
| `forwardedFrom`, `replyToUrl`, `author`, `edited`, `poll` | when present |

With `includeChannelInfo` on, each channel also gets one item with its title, description and subscriber count (`"type": "channel"`).

## Input

```json
{
  "channels": ["telegram", "@durov", "https://t.me/some_channel"],
  "maxMessagesPerChannel": 200,
  "searchQuery": "",
  "dateFrom": "2026-12-01",
  "onlyNewMessages": false,
  "includeChannelInfo": true
}
```

- `channels`: usernames or links of public channels.
- `maxMessagesPerChannel`: newest first; default 100.
- `searchQuery`: optional keyword or phrase.
- `dateFrom`: optional; stop at posts older than this date (UTC).
- `onlyNewMessages`: monitor mode, see below.

## Monitor mode: alerts for new posts

1. Set `"onlyNewMessages": true` and run it once. It returns the latest posts and remembers the newest one per channel (and per keyword, if you search).
2. Run it on a schedule (cron, Task Scheduler, or an Apify Schedule), for example every 15 minutes.
3. Send each run's output wherever you need it (a webhook, Slack, n8n, e-mail). Each run's dataset contains only posts published since the previous run, so an empty dataset means nothing new.

The state lives in a named key-value store, `telegram-channel-monitor-state` (locally: `storage/key_value_stores/telegram-channel-monitor-state/`). Delete it to start from scratch.

## Limits you should know about

- **Public channels only.** If a channel has no web preview at `t.me/s/<name>` (private channels, invite links, most groups, user accounts), it cannot be read without logging in, and this tool never logs in. Such channels are skipped and listed in the `OUTPUT` record of the run, with the reason.
- **Comments are not included**; the public preview does not expose them.
- View and reaction counts are rounded by Telegram for large numbers (`3.16M`).
- Some channels restrict media in the web preview; text and metadata still come through.

## Speed and cost

About 20 posts per request and one request every 0.7 seconds, so roughly 1,500 posts per minute per channel. A proxy is usually not needed.

## Is it legal?

The tool reads only pages that Telegram publishes openly for everyone without login. It does not bypass any access control. You are responsible for how you use the data; if posts contain personal data, make sure you have a lawful reason to process it.

## Layout

| Path | What |
|---|---|
| `src/tg.py` | URL building and HTML parsing of the public preview |
| `src/main.py` | Actor entry point: input, paging, retries with back-off, monitor state |
| `.actor/` | Actor definition, input and dataset schemas |
| `tests/` | parser tests and fixtures |
