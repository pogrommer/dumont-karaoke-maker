"""Public LyricDown search/catalog adapter. Fetch lyrics only on explicit selection."""
import concurrent.futures
import re
import unicodedata
from urllib.parse import quote
import requests
from bs4 import BeautifulSoup

BASE = "https://www.lyricdown.com"
PATH = re.compile(r"^/(?:lyrics|lrc)/[a-zA-Z0-9%_-]+-\d+$")


def norm(value):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", value).casefold()))


def page(path):
    response = requests.get(BASE + path, headers={"User-Agent": "Mozilla/5.0 (compatible; DumontKaraokeMaker/1.0)"}, timeout=12)
    response.raise_for_status()
    return BeautifulSoup(response.text, "html.parser")


def catalog(soup, artist, title):
    rows = {}
    for link in soup.select('main a[href]'):
        path = link.get("href", "")
        if not PATH.fullmatch(path):
            continue
        name = link.get_text(" ", strip=True)
        if not name or norm(title) not in norm(name):
            continue
        ident = path.rsplit("-", 1)[-1]
        if ident not in rows or path.startswith("/lrc/"):
            rows[ident] = dict(id=ident, artist=artist, title=name, album="", duration=None,
                               path=path, url=BASE+path, synced=path.startswith("/lrc/"))
    return list(rows.values())


def search(artist, title):
    if not title.strip():
        return []
    if not artist.strip():
        return catalog(page("/search?q=" + quote(title)), artist, title)
    # Site's combined song query misses known tracks; resolve artist catalogs instead.
    soup = page("/search?q=" + quote(artist))
    links = [(a["href"], a.get_text(" ", strip=True)) for a in soup.select('[data-search-panel="artists"] a[href^="/artist/"]')
             if norm(artist) in norm(a.get_text(" ", strip=True))][:3]
    result = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures = [(pool.submit(page, path), name) for path, name in links]
        for future, name in futures:
            result.extend(catalog(future.result(), name, title))
    if not result:
        result = catalog(soup, artist, title)
    return result[:15]


def lyrics(path):
    if not PATH.fullmatch(path):
        raise ValueError("Неверная ссылка LyricDown")
    lrc_path = "/lrc/" + path.split("/", 2)[2]
    try:
        soup = page(lrc_path)
        box = soup.select_one("pre.lrc-box")
    except requests.HTTPError as error:
        if error.response.status_code != 404:
            raise
        box = None
    lrc = box.get_text("\n", strip=True) if box else ""
    if not re.search(r"\[\d+:\d+", lrc):
        lrc = ""
    if lrc:
        plain = "\n".join(re.sub(r"\[[^]]*\]", "", line).strip() for line in lrc.splitlines()).strip()
    else:
        soup = page("/lyrics/" + path.split("/", 2)[2])
        plain = "\n".join(x.get_text(" ", strip=True) for x in soup.select(".lyrics-container .lyric-line"))
    if not plain.strip():
        raise ValueError("LyricDown не вернул текст")
    return dict(plain=plain, lrc=lrc, synced=bool(lrc))
