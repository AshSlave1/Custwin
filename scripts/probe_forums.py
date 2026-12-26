"""Проба 7themes: шаг 2 — раздел /forum/<id> и ссылки на темы."""
import httpx
from selectolax.lexbor import LexborHTMLParser

UA = {"User-Agent": "Mozilla/5.0 CustMgr"}
BASE = "https://7themes.su"


def normalize(href: str) -> str:
    if href.startswith("//"):
        return "https:" + href
    if href.startswith("/"):
        return BASE + href
    return href


def dump(html: str, note: str) -> None:
    tree = LexborHTMLParser(html)
    seen = set()
    print(f"\n=== {note} ===")
    for a in tree.css("a[href]"):
        href = normalize(str(a.attributes.get("href", "")))
        cls = " ".join((a.attributes.get("class") or "").split())
        title = a.text(strip=True)[:70]
        key = (cls, href.split("?")[0])
        if key in seen or not title:
            continue
        seen.add(key)
        print(f'class="{cls}" href="{href}" title="{title}"')


r = httpx.get(f"{BASE}/forum/22", headers=UA, timeout=10)  # Оформление Windows 10
print("section:", r.status_code, len(r.text))
dump(r.text, "РАЗДЕЛ /forum/22 (темы)")
