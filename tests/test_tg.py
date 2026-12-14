import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from src import tg  # noqa: E402

FIX = pathlib.Path(__file__).parent / "fixtures" / "telegram_page.html"


def test_normalize_channel():
    assert tg.normalize_channel("durov") == "durov"
    assert tg.normalize_channel("@durov") == "durov"
    assert tg.normalize_channel("https://t.me/s/durov/123?single") == "durov"
    assert tg.normalize_channel("t.me/Durov_Channel") == "Durov_Channel"
    assert tg.normalize_channel("https://t.me/+AbCdEf123") is None
    assert tg.normalize_channel("https://t.me/joinchat/XYZ") is None or tg.normalize_channel("https://t.me/joinchat/XYZ") == "joinchat"
    assert tg.normalize_channel("ab") is None


def test_parse_count():
    assert tg.parse_count("3.16M") == 3_160_000
    assert tg.parse_count("12.4K") == 12_400
    assert tg.parse_count("987") == 987
    assert tg.parse_count("") is None


def test_page_url():
    assert tg.page_url("durov") == "https://t.me/s/durov"
    assert tg.page_url("durov", before=100) == "https://t.me/s/durov?before=100"
    assert tg.page_url("durov", before=5, query="ton coin") == "https://t.me/s/durov?q=ton%20coin&before=5"


def test_parse_fixture_page():
    page = tg.parse_page(FIX.read_text(encoding="utf-8"), "telegram")
    msgs = page["messages"]
    assert len(msgs) == 20
    ids = [m["messageId"] for m in msgs]
    assert ids == sorted(ids), "messages come oldest first"
    assert page["before"] and page["before"] <= ids[0]
    last = msgs[-1]
    assert last["channel"] == "telegram" and last["url"] == f"https://t.me/telegram/{last['messageId']}"
    assert last["date"].startswith("20") and "T" in last["date"]
    assert isinstance(last["views"], int) and last["views"] > 1000
    assert last["text"] and "\n" in last["text"]
    assert any(m["photos"] or m["videos"] for m in msgs)
    assert any(m.get("linkPreview") for m in msgs)
    ch = page["channel"]
    assert ch and ch["title"] and ch["subscribers"] > 1_000_000


def test_reactions_and_counters():
    page = tg.parse_page((FIX.parent / "durov_page.html").read_text(encoding="utf-8"), "durov")
    with_r = [m for m in page["messages"] if m.get("reactions")]
    assert with_r, "durov posts have reactions"
    for m in with_r:
        for r in m["reactions"]:
            assert r["emoji"] and isinstance(r["count"], int) and r["count"] > 0
            assert r["emoji"] != "custom" or r["customEmojiId"].isdigit()
    assert any(r["emoji"] == "stars" for m in with_r for r in m["reactions"])
    ch = page["channel"]
    assert ch["subscribers"] > 1_000_000 and "photoCount" in ch and "photos" not in ch
