"""Parser for Telegram's public web preview (https://t.me/s/<channel>). No login, no API keys."""
from __future__ import annotations

import re
from urllib.parse import quote

from bs4 import BeautifulSoup, Tag

BASE = "https://t.me"
_BG = re.compile(r"background-image:\s*url\(['\"]?([^'\")]+)")
_MULT = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}


def normalize_channel(value: str) -> str | None:
    """Accepts 'durov', '@durov', 't.me/durov', 'https://t.me/s/durov/123' -> 'durov'. Returns None for invite links."""
    v = (value or "").strip()
    v = re.sub(r"^(https?://)?(www\.)?(t\.me|telegram\.me|telegram\.dog)/", "", v, flags=re.I)
    v = re.sub(r"^s/", "", v).lstrip("@")
    v = v.split("/")[0].split("?")[0]
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,31}", v or ""):
        return None  # private invite links (+abc, joinchat) and malformed names cannot be read without login
    return v


def page_url(channel: str, before: int | None = None, query: str | None = None) -> str:
    params = []
    if query:
        params.append("q=" + quote(query))
    if before:
        params.append(f"before={before}")
    return f"{BASE}/s/{channel}" + ("?" + "&".join(params) if params else "")


def parse_count(text: str | None) -> int | None:
    """'3.16M' -> 3160000, '12.4K' -> 12400, '987' -> 987."""
    if not text:
        return None
    m = re.search(r"([\d.,]+)\s*([KMB])?", text.strip().upper().replace(" ", ""))
    if not m:
        return None
    try:
        return int(round(float(m.group(1).replace(",", "")) * _MULT.get(m.group(2) or "", 1)))
    except ValueError:
        return None


def _text(node: Tag | None) -> str | None:
    if node is None:
        return None
    node = BeautifulSoup(str(node), "lxml")  # work on a copy
    for br in node.find_all("br"):
        br.replace_with("\n")
    t = node.get_text()
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    t = re.sub(r" ?\n ?", "\n", t).strip()
    return t or None


def _bg(node: Tag | None) -> str | None:
    if node is None:
        return None
    m = _BG.search(node.get("style", ""))
    return m.group(1) if m else None


def parse_message(m: Tag) -> dict | None:
    post = m.get("data-post")
    if not post or "/" not in post:
        return None
    channel, mid = post.rsplit("/", 1)
    text_node = None
    for cand in m.select(".tgme_widget_message_text"):
        if cand.find_parent(class_="tgme_widget_message_reply") is None:
            text_node = cand  # the last non-reply text block is the message body
    time = m.select_one(".tgme_widget_message_date time[datetime]")
    meta = m.select_one(".tgme_widget_message_meta")
    item: dict = {
        "type": "message",
        "channel": channel,
        "messageId": int(mid) if mid.isdigit() else mid,
        "url": f"{BASE}/{post}",
        "date": time["datetime"] if time else None,
        "text": _text(text_node),
        "views": parse_count(_text(m.select_one(".tgme_widget_message_views"))),
        "edited": bool(meta and "edited" in meta.get_text().lower()),
        "author": _text(m.select_one(".tgme_widget_message_from_author")),
        "isService": "service_message" in (m.get("class") or []),
    }
    fwd = m.select_one(".tgme_widget_message_forwarded_from_name")
    if fwd is not None:
        item["forwardedFrom"] = {"name": _text(fwd), "url": fwd.get("href")}
    reply = m.select_one("a.tgme_widget_message_reply")
    if reply is not None:
        item["replyToUrl"] = reply.get("href")

    links, hashtags, mentions = [], [], []
    if text_node is not None:
        for a in text_node.find_all("a", href=True):
            href, label = a["href"], a.get_text()
            if label.startswith("#") or "?q=%23" in href:
                hashtags.append(label.lstrip("#"))
            elif label.startswith("@"):
                mentions.append(label.lstrip("@"))
            else:
                links.append(href)
    item["links"] = list(dict.fromkeys(links))
    item["hashtags"] = list(dict.fromkeys(hashtags))
    item["mentions"] = list(dict.fromkeys(mentions))

    item["photos"] = [u for u in (_bg(p) for p in m.select(".tgme_widget_message_photo_wrap")) if u]
    videos = []
    for v in m.select(".tgme_widget_message_video_player, .tgme_widget_message_roundvideo_player"):
        vid = v.select_one("video")
        videos.append({
            "url": vid.get("src") if vid else None,
            "thumbnail": _bg(v.select_one(".tgme_widget_message_video_thumb, .tgme_widget_message_roundvideo_thumb")),
            "duration": _text(v.select_one(".message_video_duration, time.message_video_duration")),
        })
    item["videos"] = videos
    docs = [{"title": _text(d.select_one(".tgme_widget_message_document_title")),
             "info": _text(d.select_one(".tgme_widget_message_document_extra"))}
            for d in m.select(".tgme_widget_message_document")]
    if docs:
        item["documents"] = docs
    lp = m.select_one("a.tgme_widget_message_link_preview")
    if lp is not None:
        item["linkPreview"] = {
            "url": lp.get("href"),
            "siteName": _text(lp.select_one(".link_preview_site_name")),
            "title": _text(lp.select_one(".link_preview_title")),
            "description": _text(lp.select_one(".link_preview_description")),
            "image": _bg(lp.select_one(".link_preview_image, .link_preview_right_image")),
        }
    poll_q = m.select_one(".tgme_widget_message_poll_question")
    if poll_q is not None:
        item["poll"] = {
            "question": _text(poll_q),
            "options": [{"text": _text(o.select_one(".tgme_widget_message_poll_option_text")),
                         "percent": _text(o.select_one(".tgme_widget_message_poll_option_percent"))}
                        for o in m.select(".tgme_widget_message_poll_option")],
        }
    reactions = []
    for r in m.select(".tgme_widget_message_reactions .tgme_reaction"):
        emoji = r.select_one("b, .emoji")
        whole = r.get_text(" ", strip=True)
        label = emoji.get_text(strip=True) if emoji else None
        count = parse_count(whole.replace(label, "") if label else whole)
        entry = {"emoji": label, "count": count}
        if not label:
            custom = r.select_one("tg-emoji[emoji-id]")
            if "tgme_reaction_paid" in (r.get("class") or []):
                entry["emoji"] = "stars"  # paid reactions (Telegram Stars)
            elif custom is not None:
                entry["emoji"], entry["customEmojiId"] = "custom", custom["emoji-id"]
            else:
                entry["emoji"] = "unknown"
        reactions.append(entry)
    if reactions:
        item["reactions"] = reactions
    item["mediaTypes"] = [k for k, present in (("photo", item["photos"]), ("video", videos), ("document", docs),
                                               ("poll", poll_q is not None), ("link", lp is not None)) if present]
    return item


def parse_channel_info(soup: BeautifulSoup, channel: str) -> dict | None:
    title = soup.select_one(".tgme_channel_info_header_title")
    if title is None:
        return None
    info: dict = {
        "type": "channel",
        "channel": channel,
        "url": f"{BASE}/{channel}",
        "title": _text(title),
        "username": (_text(soup.select_one(".tgme_channel_info_header_username")) or "").lstrip("@") or channel,
        "description": _text(soup.select_one(".tgme_channel_info_description")),
        "verified": soup.select_one(".tgme_channel_info_header_labels .verified-icon") is not None,
        "photo": (soup.select_one(".tgme_page_photo_image img") or {}).get("src"),
    }
    for c in soup.select(".tgme_channel_info_counter"):
        kind = (_text(c.select_one(".counter_type")) or "").lower()
        if kind:
            key = "subscribers" if kind.startswith("subscriber") else kind.rstrip("s") + "Count"
            info[key] = parse_count(_text(c.select_one(".counter_value")))
    return info


def parse_page(html: str, channel: str) -> dict:
    """Returns {'messages': [...] newest last, 'channel': {...}|None, 'before': int|None}."""
    soup = BeautifulSoup(html, "lxml")
    messages = [x for x in (parse_message(m) for m in soup.select(".tgme_widget_message[data-post]")) if x]
    more = soup.select_one("a.tme_messages_more[data-before]")
    before = int(more["data-before"]) if more and more.get("data-before", "").isdigit() else None
    if before is None:
        href = (soup.select_one("a.tme_messages_more[href*='before=']") or {}).get("href", "")
        m = re.search(r"before=(\d+)", href)
        before = int(m.group(1)) if m else None
    return {"messages": messages, "channel": parse_channel_info(soup, channel), "before": before}
