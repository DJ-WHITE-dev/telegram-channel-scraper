"""Telegram Public Channel Scraper & Monitor — Apify Actor entry point."""
from __future__ import annotations

import asyncio
import datetime as dt

import httpx
from apify import Actor

from . import tg

STATE_STORE = "telegram-channel-monitor-state"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.8",
}


async def fetch(client: httpx.AsyncClient, url: str) -> tuple[str | None, str]:
    """Returns (html or None, reason). Retries on 429/5xx with backoff."""
    delay = 2.0
    for attempt in range(5):
        try:
            r = await client.get(url)
        except httpx.HTTPError as ex:
            reason = f"network error: {type(ex).__name__}"
        else:
            if r.status_code == 200:
                if "/s/" not in str(r.url):
                    return None, "no public web preview (channel is private, does not exist, or is a user/group)"
                return r.text, "ok"
            if r.status_code == 404:
                return None, "not found"
            reason = f"HTTP {r.status_code}"
        Actor.log.warning(f"{url}: {reason}, retry {attempt + 1}/5 in {delay:.0f}s")
        await asyncio.sleep(delay)
        delay *= 2
    return None, reason


def parse_date(value) -> dt.datetime | None:
    if not value:
        return None
    try:
        d = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        Actor.log.warning(f"dateFrom '{value}' is not an ISO date (YYYY-MM-DD); ignoring it")
        return None
    return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)


async def main() -> None:
    async with Actor:
        inp = await Actor.get_input() or {}
        raw = inp.get("channels") or []
        channels, bad = [], []
        for c in raw:
            n = tg.normalize_channel(c)
            if n is None:
                bad.append(c)
            elif n not in channels:
                channels.append(n)
        if bad:
            Actor.log.warning(f"Skipped (not a public channel username/link): {bad}")
        if not channels:
            await Actor.fail(status_message="No valid public channel usernames in 'channels'.")
            return

        max_per = max(1, int(inp.get("maxMessagesPerChannel") or 100))
        query = (inp.get("searchQuery") or "").strip() or None
        date_from = parse_date(inp.get("dateFrom"))
        only_new = bool(inp.get("onlyNewMessages"))
        include_info = inp.get("includeChannelInfo", True)

        store = await Actor.open_key_value_store(name=STATE_STORE) if only_new else None
        state: dict = (await store.get_value("STATE") or {}) if store else {}

        proxy_url = None
        if inp.get("proxyConfiguration"):
            proxy_cfg = await Actor.create_proxy_configuration(actor_proxy_input=inp["proxyConfiguration"])
            proxy_url = await proxy_cfg.new_url() if proxy_cfg else None

        total, skipped, limit_hit = 0, {}, False
        async with httpx.AsyncClient(headers=HEADERS, timeout=30, follow_redirects=True, proxy=proxy_url) as client:
            for ch in channels:
                if limit_hit:
                    break
                state_key = f"{ch}?q={query}" if query else ch
                last_id = int(state.get(state_key, 0)) if only_new else 0
                before, got, newest, first_page = None, 0, 0, True
                while got < max_per and not limit_hit:
                    html, reason = await fetch(client, tg.page_url(ch, before, query))
                    if html is None:
                        if first_page:
                            skipped[ch] = reason
                            Actor.log.warning(f"@{ch}: {reason}")
                        break
                    page = tg.parse_page(html, ch)
                    if first_page:
                        if page["channel"] is None and not page["messages"]:
                            skipped[ch] = "no public web preview"
                            Actor.log.warning(f"@{ch}: no public web preview")
                            break
                        if include_info and page["channel"]:
                            res = await Actor.push_data(page["channel"])
                            limit_hit = bool(getattr(res, "event_charge_limit_reached", False))
                        first_page = False
                    batch, stop = [], False
                    for m in reversed(page["messages"]):  # newest first
                        mid = m["messageId"] if isinstance(m["messageId"], int) else 0
                        if only_new and mid <= last_id:
                            stop = True
                            break
                        if date_from and m["date"] and dt.datetime.fromisoformat(m["date"]) < date_from:
                            stop = True
                            break
                        if query:
                            m["searchQuery"] = query
                        batch.append(m)
                        newest = max(newest, mid)
                        if got + len(batch) >= max_per:
                            stop = True
                            break
                    if batch and not limit_hit:
                        res = await Actor.push_data(batch)
                        limit_hit = bool(getattr(res, "event_charge_limit_reached", False))
                        got += len(batch)
                        total += len(batch)
                    if stop or not page["before"] or not page["messages"]:
                        break
                    before = page["before"]
                    await asyncio.sleep(0.7)  # stay gentle with t.me
                if only_new and newest > last_id:
                    state[state_key] = newest
                Actor.log.info(f"@{ch}: {got} message(s)" + (f" newer than #{last_id}" if only_new and last_id else ""))
                await Actor.set_status_message(f"{total} messages from {channels.index(ch) + 1}/{len(channels)} channels")

        if store:
            await store.set_value("STATE", state)
        await Actor.set_value("OUTPUT", {"messages": total, "channels": len(channels), "skipped": skipped,
                                         "stoppedByChargeLimit": limit_hit})
        msg = f"Done: {total} messages from {len(channels) - len(skipped)} channel(s)"
        if skipped:
            msg += f", {len(skipped)} skipped (see OUTPUT)"
        if limit_hit:
            msg += "; stopped at your max charge limit"
        await Actor.set_status_message(msg)
