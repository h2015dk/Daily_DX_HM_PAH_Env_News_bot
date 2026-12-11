"""
戴奧辛／重金屬／PAHs 每日新聞 LINE 推播機器人

流程：
  1. 從 Google News RSS、Bing News RSS 抓國內（繁中）與國外（英文）候選新聞
  2. 去重、排除已推播過的新聞、用關鍵字預篩
  3. Claude 第一階段：判斷是否真的與戴奧辛／重金屬／PAHs 有關、國內或國外、優先類別、相關分數
  4. 每區取前幾名抓全文
  5. Claude 第二階段：依全文再確認相關性，寫「為何挑選」與「摘要」
  6. 國內、國外各取 3 則，組成 1 則 Flex Message（carousel，6 個框）推播到 LINE
  7. 記錄已推播新聞，避免隔天重複

用法：
  python news_bot.py            # 正式執行（同一天已推播過就跳過）
  python news_bot.py --force    # 同一天已推播過仍強制再推
  python news_bot.py --dry-run  # 不推播、不寫紀錄，只輸出 flex JSON 到 output/
"""

from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import json
import os
import re
import sys
import time
import traceback
import urllib.parse
from pathlib import Path
from zoneinfo import ZoneInfo

import feedparser
import requests

import config

TZ = ZoneInfo("Asia/Taipei")
ROOT = Path(__file__).resolve().parent
HISTORY_PATH = ROOT / "data" / "history.json"
OUTPUT_DIR = ROOT / "output"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
HTTP_TIMEOUT = 20


def log(msg: str) -> None:
    print(f"[{dt.datetime.now(TZ):%H:%M:%S}] {msg}", flush=True)


# ═════════════════════════════════════════════════════════
# 1. 抓候選新聞
# ═════════════════════════════════════════════════════════
def _parse_time(entry) -> dt.datetime | None:
    for key in ("published", "updated"):
        val = entry.get(key)
        if val:
            try:
                t = email.utils.parsedate_to_datetime(val)
                if t.tzinfo is None:
                    t = t.replace(tzinfo=dt.timezone.utc)
                return t.astimezone(TZ)
            except Exception:
                pass
    return None


def _clean_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = re.sub(r"&nbsp;|&#160;", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _bing_real_url(link: str) -> str:
    """Bing RSS 連結是 apiclick 轉址，取出 url 參數中的原始網址。"""
    try:
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(link).query)
        if "url" in qs:
            return qs["url"][0]
    except Exception:
        pass
    return link


def fetch_feed(url: str) -> list:
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=HTTP_TIMEOUT)
        r.raise_for_status()
        return feedparser.parse(r.content).entries
    except Exception as e:
        log(f"  RSS 失敗：{url[:90]}… ({e})")
        return []


def google_news(query: str, lang: str, days: int) -> list[dict]:
    q = urllib.parse.quote(f"{query} when:{days}d")
    if lang == "zh":
        url = f"https://news.google.com/rss/search?q={q}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
    else:
        url = f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
    out = []
    for e in fetch_feed(url):
        title = e.get("title", "")
        source = (e.get("source") or {}).get("title", "")
        if source and title.endswith(f" - {source}"):
            title = title[: -len(f" - {source}")]
        out.append(
            dict(
                title=title.strip(),
                link=e.get("link", ""),
                source=source,
                published=_parse_time(e),
                snippet="",
                lang=lang,
                feed="google",
            )
        )
    return out


def bing_news(query: str, lang: str) -> list[dict]:
    q = urllib.parse.quote(query)
    mkt = "zh-TW" if lang == "zh" else "en-US"
    url = f"https://www.bing.com/news/search?q={q}&format=rss&mkt={mkt}&setlang={mkt}"
    out = []
    for e in fetch_feed(url):
        out.append(
            dict(
                title=_clean_html(e.get("title", "")),
                link=_bing_real_url(e.get("link", "")),
                source=e.get("news_source", "") or "",
                published=_parse_time(e),
                snippet=_clean_html(e.get("summary", ""))[:300],
                lang=lang,
                feed="bing",
            )
        )
    return out


def collect_candidates(days: int) -> list[dict]:
    items: list[dict] = []
    for lang, queries in (("zh", config.QUERIES_ZH), ("en", config.QUERIES_EN)):
        for q in queries:
            items += google_news(q, lang, days)
            items += bing_news(q, lang)
            time.sleep(0.4)
    log(f"原始候選 {len(items)} 則")
    return items


# ═════════════════════════════════════════════════════════
# 2. 去重、排除歷史、時間與關鍵字篩選
# ═════════════════════════════════════════════════════════
def norm_title(t: str) -> str:
    t = re.sub(r"[\s\W_]+", "", t.lower())
    return t[:40]


def filter_candidates(items: list[dict], history: dict, days: int) -> list[dict]:
    now = dt.datetime.now(TZ)
    sent_urls = {h["url"] for h in history.get("sent", [])}
    sent_titles = {norm_title(h["title"]) for h in history.get("sent", [])}
    kws = [k.lower() for k in config.PREFILTER_KEYWORDS]

    seen: dict[str, dict] = {}
    for it in items:
        if not it["title"] or not it["link"]:
            continue
        if it["published"] and (now - it["published"]).days > days:
            continue
        key = norm_title(it["title"])
        if it["link"] in sent_urls or key in sent_titles:
            continue
        text = f"{it['title']} {it['snippet']}".lower()
        if not any(k in text for k in kws):
            continue
        # 同標題保留：有直接連結（Bing）且有摘要的版本優先
        old = seen.get(key)
        if old is None or (old["feed"] == "google" and it["feed"] == "bing"):
            if old and not it["source"]:
                it["source"] = old["source"]
            seen[key] = it
        elif old["feed"] == "bing" and not old["source"] and it["source"]:
            old["source"] = it["source"]

    result = sorted(
        seen.values(),
        key=lambda x: x["published"] or now - dt.timedelta(days=days),
        reverse=True,
    )
    for i, it in enumerate(result):
        it["id"] = f"c{i}"
    log(f"篩選後候選 {len(result)} 則")
    return result


# ═════════════════════════════════════════════════════════
# 3. Claude API
# ═════════════════════════════════════════════════════════
def call_claude(system: str, user: str, max_tokens: int = 8000) -> str:
    key = os.environ["ANTHROPIC_API_KEY"]
    model = os.environ.get("ANTHROPIC_MODEL") or config.DEFAULT_MODEL
    body = {
        "model": model,
        "max_tokens": max_tokens,
        "system": system,
        "messages": [{"role": "user", "content": user}],
    }
    headers = {
        "x-api-key": key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    last_err = None
    for attempt in range(4):
        try:
            r = requests.post(
                "https://api.anthropic.com/v1/messages",
                headers=headers,
                json=body,
                timeout=180,
            )
            if r.status_code in (429, 500, 502, 503, 529):
                raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
            r.raise_for_status()
            data = r.json()
            return "".join(b.get("text", "") for b in data["content"] if b["type"] == "text")
        except Exception as e:
            last_err = e
            log(f"  Claude API 第 {attempt + 1} 次失敗：{e}")
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"Claude API 失敗：{last_err}")


def parse_json(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start = min([i for i in (text.find("["), text.find("{")) if i >= 0], default=-1)
    if start < 0:
        raise ValueError(f"回應中找不到 JSON：{text[:200]}")
    end = max(text.rfind("]"), text.rfind("}"))
    return json.loads(text[start : end + 1])


CATEGORY_RUBRIC = "\n".join(f"{k}. {v}" for k, v in config.CATEGORIES.items())

STAGE1_SYSTEM = f"""你是臺灣環境部大氣環境司委辦計畫的新聞分析助理，負責篩選與「戴奧辛（PCDD/Fs）、重金屬（汞、鉛、鎘、砷、鉻、鎳等）、多環芳香烴（PAHs，含苯駢芘 BaP）」有關的新聞。

判斷規則：
- relevant：新聞內容必須實質涉及上述污染物（排放、檢測、超標、管制、健康風險、污染事件、控制技術等）。只是提到「空污」「PM2.5」「碳排」「溫室氣體」而未涉及上述污染物者，relevant=false。股市、產品廣告、與污染無關的「鉛筆」「汞燈」等也是 false。
- region：事件發生地在臺灣為 "domestic"；其他國家／地區為 "foreign"（中文報導他國事件也算 foreign）。
- category（數字越小越優先，選最符合的一項）：
{CATEGORY_RUBRIC}
  說明：1 指焚化爐（含垃圾焚化、廢棄物焚化、WtE）或鋼鐵業（含煉鋼、燒結、電弧爐、煉焦）相關；2 指各國法規、排放標準、管制措施的研修、預告、發布；3 指 BAT／BREF／技術指引文件；4 指污染物相關意外事故（火災、洩漏、超標事件）；5 指專家學者發言；6 指環保團體記者會或聲明。同時符合多項時選數字最小者。
- score：1–5，對「固定污染源戴奧辛／重金屬／PAHs 管制業務」的參考價值，5 最高。

只輸出 JSON 陣列，不要任何其他文字。"""

STAGE2_SYSTEM = f"""你是臺灣環境部大氣環境司委辦計畫的新聞分析助理。以下每則新聞附有全文（可能只有標題或片段）。請依內容：

1. relevant：再次確認是否實質涉及戴奧辛、重金屬或 PAHs。不是就填 false。
2. category：依下列優先類別（數字越小越優先）重新判定：
{CATEGORY_RUBRIC}
3. title_zh：繁體中文標題（中文新聞沿用原標題；外文新聞翻成繁體中文，30 字內）。
4. reason：「此新聞為何被挑選」，40–60 字，說明與戴奧辛／重金屬／PAHs 管制業務的關聯（例如可供排放標準研修參考、涉及焚化爐超標事件等）。
5. summary：新聞摘要，90–130 字，只能根據提供的內容撰寫，不得補充原文沒有的數據、日期或結論。若只有標題或片段而無全文，摘要開頭加「（僅依標題／摘要）」。
6. event_key：用 10 字內描述事件（例如「某焚化廠戴奧辛超標」），不同新聞報導同一事件時 event_key 須相同。

用語：繁體中文（臺灣用字），使用「戴奧辛、粒狀物、固定污染源、空品」；PAHs 中的苯類化合物寫作「苯駢」（如苯駢芘）；年份可用西元。
只輸出 JSON 陣列，不要任何其他文字。"""


def stage1_classify(cands: list[dict]) -> dict[str, dict]:
    lines = []
    for c in cands:
        date = c["published"].strftime("%Y-%m-%d") if c["published"] else "未知"
        lines.append(
            json.dumps(
                dict(id=c["id"], title=c["title"], source=c["source"], date=date,
                     snippet=c["snippet"][:200]),
                ensure_ascii=False,
            )
        )
    user = (
        "請逐則判斷下列新聞，輸出格式：\n"
        '[{"id":"c0","relevant":true,"region":"domestic","category":1,"score":4}, ...]\n\n'
        + "\n".join(lines)
    )
    res = parse_json(call_claude(STAGE1_SYSTEM, user))
    return {r["id"]: r for r in res if isinstance(r, dict) and "id" in r}


# ═════════════════════════════════════════════════════════
# 4. 抓全文
# ═════════════════════════════════════════════════════════
def fetch_article(url: str) -> tuple[str, str]:
    """回傳 (最終網址, 全文)。抓不到就回傳 (原網址, "")。"""
    try:
        import trafilatura

        r = requests.get(url, headers={"User-Agent": UA}, timeout=HTTP_TIMEOUT,
                         allow_redirects=True)
        final = r.url
        if "news.google.com" in urllib.parse.urlparse(final).netloc:
            return url, ""   # Google News 轉址無法直接解析，保留原連結
        text = trafilatura.extract(r.text, include_comments=False, include_tables=False) or ""
        return final, text.strip()
    except Exception as e:
        log(f"  全文抓取失敗：{url[:80]} ({e})")
        return url, ""


def stage2_write(cands: list[dict]) -> dict[str, dict]:
    blocks = []
    for c in cands:
        body = c.get("fulltext") or c["snippet"] or "（無全文）"
        blocks.append(
            f"### id={c['id']}\n標題：{c['title']}\n來源：{c['source']}\n"
            f"日期：{c['published']:%Y-%m-%d}\n內容：\n{body[:config.MAX_ARTICLE_CHARS]}"
            if c["published"] else
            f"### id={c['id']}\n標題：{c['title']}\n來源：{c['source']}\n"
            f"內容：\n{body[:config.MAX_ARTICLE_CHARS]}"
        )
    user = (
        "輸出格式：\n"
        '[{"id":"c0","relevant":true,"category":1,"title_zh":"...","reason":"...",'
        '"summary":"...","event_key":"..."}, ...]\n\n' + "\n\n".join(blocks)
    )
    res = parse_json(call_claude(STAGE2_SYSTEM, user, max_tokens=12000))
    return {r["id"]: r for r in res if isinstance(r, dict) and "id" in r}


# ═════════════════════════════════════════════════════════
# 5. 選稿
# ═════════════════════════════════════════════════════════
def rank_key(c: dict):
    ts = c["published"].timestamp() if c["published"] else 0
    return (int(c.get("category", 8)), -int(c.get("score", 1)), -ts)


def select_news(cands: list[dict]) -> dict[str, list[dict]]:
    # 第一階段
    batch = cands[: config.MAX_CANDIDATES_TO_LLM]
    log(f"Claude 第一階段分類 {len(batch)} 則…")
    s1 = stage1_classify(batch)
    for c in batch:
        r = s1.get(c["id"], {})
        c.update(
            relevant=bool(r.get("relevant")),
            region=r.get("region", "domestic" if c["lang"] == "zh" else "foreign"),
            category=int(r.get("category", 8) or 8),
            score=int(r.get("score", 1) or 1),
        )
    relevant = [c for c in batch if c["relevant"]]
    log(f"  判定相關 {len(relevant)} 則")

    shortlist = []
    for region in ("domestic", "foreign"):
        pool = sorted([c for c in relevant if c["region"] == region], key=rank_key)
        shortlist += pool[: config.TOP_PER_REGION_FOR_FETCH]

    # 抓全文
    log(f"抓取 {len(shortlist)} 則全文…")
    for c in shortlist:
        final, text = fetch_article(c["link"])
        c["link"] = final
        c["fulltext"] = text

    # 第二階段
    log("Claude 第二階段撰寫摘要…")
    s2 = stage2_write(shortlist)
    finals = []
    for c in shortlist:
        r = s2.get(c["id"])
        if not r or not r.get("relevant"):
            continue
        c.update(
            category=int(r.get("category", c["category"]) or c["category"]),
            title_zh=r.get("title_zh") or c["title"],
            reason=r.get("reason", ""),
            summary=r.get("summary", ""),
            event_key=r.get("event_key", c["id"]),
        )
        finals.append(c)

    picked: dict[str, list[dict]] = {}
    for region, n in (("domestic", config.N_DOMESTIC), ("foreign", config.N_FOREIGN)):
        used_events, chosen = set(), []
        for c in sorted([x for x in finals if x["region"] == region], key=rank_key):
            if c["event_key"] in used_events:
                continue
            used_events.add(c["event_key"])
            chosen.append(c)
            if len(chosen) == n:
                break
        picked[region] = chosen
    return picked


# ═════════════════════════════════════════════════════════
# 6. Flex Message
# ═════════════════════════════════════════════════════════
def _trim(s: str, n: int) -> str:
    s = (s or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def make_bubble(c: dict, region_label: str, idx: int) -> dict:
    cat = int(c["category"])
    color = config.CATEGORY_COLORS.get(cat, "#566573")
    date = c["published"].strftime("%Y-%m-%d") if c.get("published") else ""
    meta = " · ".join(x for x in (_trim(c.get("source", ""), 24), date) if x)
    link = c["link"] if len(c["link"]) <= 1000 else c["link"][:1000]

    return {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "horizontal",
            "backgroundColor": color,
            "paddingAll": "12px",
            "contents": [
                {"type": "text", "text": f"{region_label} {idx}", "color": "#FFFFFF",
                 "weight": "bold", "size": "sm", "flex": 0},
                {"type": "text", "text": config.CATEGORIES.get(cat, "其他"),
                 "color": "#FFFFFF", "size": "sm", "align": "end"},
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "md",
            "contents": [
                {"type": "text", "text": _trim(c.get("title_zh") or c["title"], 80),
                 "weight": "bold", "size": "md", "wrap": True, "maxLines": 3},
                {"type": "text", "text": meta or " ", "size": "xxs", "color": "#888888",
                 "wrap": True},
                {"type": "separator"},
                {"type": "text", "text": "此新聞為何被挑選", "size": "xs",
                 "color": color, "weight": "bold"},
                {"type": "text", "text": _trim(c.get("reason", ""), 120) or " ",
                 "size": "sm", "wrap": True, "color": "#333333"},
                {"type": "text", "text": "新聞摘要", "size": "xs", "color": color,
                 "weight": "bold", "margin": "lg"},
                {"type": "text", "text": _trim(c.get("summary", ""), 220) or " ",
                 "size": "sm", "wrap": True, "color": "#333333"},
            ],
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "contents": [
                {"type": "button", "style": "primary", "color": color, "height": "sm",
                 "action": {"type": "uri", "label": "新聞連結", "uri": link}},
            ],
        },
    }


def build_flex(picked: dict[str, list[dict]], today: dt.date) -> dict:
    bubbles = []
    for region, label in (("foreign", "國外"), ("domestic", "國內")):
        for i, c in enumerate(picked.get(region, []), 1):
            bubbles.append(make_bubble(c, label, i))
    n_d, n_f = len(picked.get("domestic", [])), len(picked.get("foreign", []))
    alt = f"{today:%m/%d} 戴奧辛／重金屬／PAHs 新聞：國外 {n_f} 則、國內 {n_d} 則"
    return {"type": "flex", "altText": alt[:400],
            "contents": {"type": "carousel", "contents": bubbles}}


# ═════════════════════════════════════════════════════════
# 7. LINE 推播、歷史紀錄
# ═════════════════════════════════════════════════════════
def line_push(messages: list[dict]) -> None:
    token = os.environ["LINE_CHANNEL_ACCESS_TOKEN"]
    to = os.environ["LINE_TO"]
    r = requests.post(
        "https://api.line.me/v2/bot/message/push",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={"to": to, "messages": messages},
        timeout=HTTP_TIMEOUT,
    )
    if r.status_code != 200:
        raise RuntimeError(f"LINE 推播失敗 HTTP {r.status_code}: {r.text[:300]}")


def load_history() -> dict:
    if HISTORY_PATH.exists():
        return json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
    return {"last_sent_date": "", "sent": []}


def save_history(history: dict, picked: dict, today: dt.date) -> None:
    cutoff = (today - dt.timedelta(days=60)).isoformat()
    sent = [h for h in history.get("sent", []) if h["date"] >= cutoff]
    for region in picked.values():
        for c in region:
            sent.append({"date": today.isoformat(), "url": c["link"], "title": c["title"],
                         "event_key": c.get("event_key", "")})
    history = {"last_sent_date": today.isoformat(), "sent": sent}
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_PATH.write_text(json.dumps(history, ensure_ascii=False, indent=1), encoding="utf-8")


# ═════════════════════════════════════════════════════════
# main
# ═════════════════════════════════════════════════════════
def run(dry_run: bool, force: bool) -> None:
    today = dt.datetime.now(TZ).date()
    history = load_history()
    if not force and not dry_run and history.get("last_sent_date") == today.isoformat():
        log("今天已推播過，略過（要重推請加 --force）")
        return

    need = config.N_DOMESTIC + config.N_FOREIGN
    days = config.LOOKBACK_DAYS
    while True:
        raw = collect_candidates(days)
        cands = filter_candidates(raw, history, days)
        picked = select_news(cands)
        got = sum(len(v) for v in picked.values())
        log(f"選出 國內 {len(picked['domestic'])}、國外 {len(picked['foreign'])}（查 {days} 天）")
        if got >= need or days >= config.FALLBACK_DAYS:
            break
        days = config.FALLBACK_DAYS
        log(f"不足 {need} 則，放寬到 {days} 天重抓")

    if not any(picked.values()):
        raise RuntimeError("沒有找到任何相關新聞")

    flex = build_flex(picked, today)
    OUTPUT_DIR.mkdir(exist_ok=True)
    (OUTPUT_DIR / "flex.json").write_text(json.dumps(flex, ensure_ascii=False, indent=1),
                                          encoding="utf-8")
    if dry_run:
        log(f"dry-run：flex 已輸出到 {OUTPUT_DIR / 'flex.json'}，未推播")
        return

    messages = [flex]
    short = [f"國內只找到 {len(picked['domestic'])} 則"] if len(picked["domestic"]) < config.N_DOMESTIC else []
    short += [f"國外只找到 {len(picked['foreign'])} 則"] if len(picked["foreign"]) < config.N_FOREIGN else []
    if short:
        messages.append({"type": "text", "text": "（備註）" + "、".join(short) + f"，已查近 {days} 天。"})
    line_push(messages)
    save_history(history, picked, today)
    log("推播完成")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    try:
        run(args.dry_run, args.force)
    except Exception as e:
        traceback.print_exc()
        if not args.dry_run and os.environ.get("LINE_CHANNEL_ACCESS_TOKEN"):
            try:
                line_push([{"type": "text",
                            "text": f"⚠️ 污染物新聞機器人執行失敗：\n{str(e)[:400]}"}])
            except Exception:
                pass
        sys.exit(1)


if __name__ == "__main__":
    main()
