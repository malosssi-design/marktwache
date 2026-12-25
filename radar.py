"""Meldungs-Radar: liest Nachrichten-Feeds, filtert nach festen Regeln, schickt Push über ntfy
und misst danach, wie sich der Kurs entwickelt hat. Keine KI, kein Zugriff auf ein Depot."""
import html, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

FEEDS = json.loads(os.environ.get("RADAR_FEEDS", "null")) or [
    # Mehrere Adressen je Quelle: die erste lesbare zählt
    ["GlobeNewswire Übernahmen", "https://www.globenewswire.com/RssFeed/subjectcode/27-Mergers%20And%20Acquisitions/feedTitle/GlobeNewswire%20-%20Mergers%20And%20Acquisitions",
     "https://www.globenewswire.com/en/AtomFeed/subjectcode/27-Mergers%20And%20Acquisitions/feedTitle/GlobeNewswire%20-%20Mergers%20And%20Acquisitions"],
    ["PR Newswire", "https://www.prnewswire.com/rss/news-releases-list.rss"],
    ["Cointelegraph", "https://cointelegraph.com/rss"],
    ["CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/?outputType=xml", "https://www.coindesk.com/arc/outboundfeeds/rss"],
    ["CNBC", "https://www.cnbc.com/id/10001147/device/rss/rss.html"],
]
YAHOO = os.environ.get("RADAR_YAHOO", "https://query1.finance.yahoo.com")
BINANCE = os.environ.get("RADAR_BINANCE", "https://data-api.binance.vision")
NTFY = os.environ.get("RADAR_NTFY", "https://ntfy.sh/")
TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
DATA = sys.argv[1] if len(sys.argv) > 1 else "data/meldungen.json"
MAX_AGE, PER_RUN, PER_DAY, KEEP = 3 * 3600, 4, 12, 600

# Werbung von Kanzleien, Marktstudien usw.
JUNK = re.compile(r"shareholder (alert|rights|investigation|notice)|investor alert|law firm|class action|investigat|"
                  r"halper sadeh|monteverde|ademi|market (size|report|to reach)|price (prediction|analysis)|webinar", re.I)
# Reihenfolge zählt: der erste Treffer gewinnt
RULES = [
    ("ziel", "Wird übernommen", r"\bto be acquired\b|\bbe acquired by\b|\bagree[sd]? to be (acquired|taken private)|\btakeover (bid|offer) for\b|\bto be taken private\b"),
    ("kapital", "Neue Aktien oder Schulden", r"\b(public|registered direct|private placement|convertible notes?) (offering|placement)|\bprices? .{0,60}offering\b|\bprivate placement\b"),
    ("kaeufer", "Kauft Firma", r"\b(to acquire|acquires|agrees to acquire|will acquire|completes? (the )?(previously announced )?acquisition|buys)\b"),
    ("foerderung", "Staat oder Auftrag", r"\b(awarded|wins?|secures?|receives?)\b.{0,60}\b(contract|grant|award|funding|loan)\b|\bgovernment (stake|funding|contract)"),
    ("geld", "Investor steigt ein", r"\b(strategic|equity|minority) (investment|stake)|\binvests? \$|\braises? \$|\bfunding round\b|\bseries [a-f]\b|\btakes? (a )?stake"),
    ("zulassung", "Zulassung", r"\bfda (approv|clear)|\bapproves?\b.{0,40}\betf\b|\betf\b.{0,30}\b(approved|approval)"),
    ("partner", "Partnerschaft oder Listung", r"\bpartner(s|ship)\b|\bto list\b|\blisting\b|\blists\b|\bintegrat(es|ion)\b"),
    ("risiko", "Schlechte Nachricht", r"\bhack(ed)?\b|\bexploit(ed)?\b|\bbankruptcy\b|\bchapter 11\b|\brecalls?\b|\bdelist"),
]
RULES = [(k, n, re.compile(r, re.I)) for k, n, r in RULES]
HINT = {
    "ziel": "Der Sprung ist meist schon passiert. Der Kurs klebt dann knapp unter dem Angebot, und platzt der Deal, fällt er stark.",
    "kapital": "Neue Aktien verwässern oft den Wert. Häufig fällt der Kurs.",
    "kaeufer": "Käufer steigen im Schnitt kaum, oft fallen sie sogar.",
    "foerderung": "Wichtig ist, wie groß der Betrag im Verhältnis zur Firma ist.",
    "geld": "Prüfe, zu welchem Preis der Investor einsteigt und ob neue Aktien entstehen.",
    "zulassung": "Oft vorher erwartet. Dann gibt es trotz guter Nachricht Verkäufe.",
    "partner": "Klingt oft größer, als es ist. Gibt es Zahlen dazu?",
    "risiko": "Kurse schwanken jetzt besonders stark.",
}
TICK = re.compile(r"\b(?:NASDAQ|NYSE)(?:\s?(?:American|Arca|GS|GM|CM|Global Select Market|Capital Market))?\s*:\s*([A-Z]{1,5}(?:\.[A-Z])?)\b", re.I)
FIRMS = {"Nvidia": "NVDA", "Tesla": "TSLA", "Apple": "AAPL", "Amazon": "AMZN", "Microsoft": "MSFT", "Alphabet": "GOOGL", "Google": "GOOGL",
         "Meta": "META", "AMD": "AMD", "Intel": "INTC", "Palantir": "PLTR", "Coinbase": "COIN", "Robinhood": "HOOD", "Netflix": "NFLX",
         "Boeing": "BA", "Broadcom": "AVGO", "Oracle": "ORCL", "Micron": "MU", "Pfizer": "PFE", "Eli Lilly": "LLY", "Exxon": "XOM",
         "Chevron": "CVX", "Lockheed Martin": "LMT", "Disney": "DIS", "Uber": "UBER", "PayPal": "PYPL", "MicroStrategy": "MSTR"}
COINS = {"Bitcoin": "BTC", "Ethereum": "ETH", "Ether": "ETH", "Solana": "SOL", "XRP": "XRP", "Ripple": "XRP", "BNB": "BNB", "Cardano": "ADA",
         "Dogecoin": "DOGE", "Chainlink": "LINK", "Avalanche": "AVAX", "Litecoin": "LTC", "Polkadot": "DOT", "Sui": "SUI", "Uniswap": "UNI",
         "Aave": "AAVE", "Toncoin": "TON", "Hedera": "HBAR", "Stellar": "XLM", "Arbitrum": "ARB", "Aptos": "APT"}


def get(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "Mozilla/5.0 (compatible; MarktwacheRadar/1.0; +https://github.com/malosssi-design/marktwache)",
                                                          "Accept": "application/rss+xml, application/atom+xml, application/xml, application/json, */*", **(headers or {})})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read(5_000_000)


def why(ex):
    return f"HTTP {ex.code}" if isinstance(ex, urllib.error.HTTPError) else type(ex).__name__


def read(urls):
    errs = []
    for u in urls:
        try:
            items = list(parse(get(u)))
            if items:
                return items
            errs.append("leer")
        except Exception as ex:
            errs.append(why(ex))
    raise RuntimeError(", ".join(errs))


def clean(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(s or ""))).strip()


def when(s):
    try:
        d = parsedate_to_datetime(s)
    except Exception:
        try:
            d = datetime.fromisoformat((s or "").replace("Z", "+00:00"))
        except ValueError:
            return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()


def parse(raw):
    """Versteht RSS und Atom."""
    if b"<!ENTITY" in raw[:5000]:
        raise ValueError("Feed abgelehnt")
    for it in ET.fromstring(raw).iter():
        if it.tag.split("}")[-1] not in ("item", "entry"):
            continue
        f, cats = {}, []
        for c in it:
            n = c.tag.split("}")[-1]
            if n == "link":
                f.setdefault("link", (c.get("href") or c.text or "").strip())
            elif n == "category":
                cats.append(c.get("term") or c.text or "")
            else:
                f.setdefault(n, "".join(c.itertext()))
        link = f.get("link", "")
        yield {"title": clean(f.get("title")), "text": clean(f.get("description") or f.get("summary") or f.get("content"))[:3000] + " " + " ".join(cats),
               "link": link if link.startswith("https://") or link.startswith("http://") else "", "t": when(f.get("pubDate") or f.get("published") or f.get("updated"))}


def classify(e):
    if not e["title"] or JUNK.search(e["title"]):
        return None
    return next(((k, n) for k, n, r in RULES if r.search(e["title"])), None)


def asset(e):
    """Handelbarer Wert zur Meldung. Bei mehreren Firmen zählt die, die im Titel vorne steht."""
    m = TICK.search(e["title"]) or TICK.search(e["text"])
    if m:
        return "aktie", m.group(1).upper()
    best = None
    for kind, table in (("aktie", FIRMS), ("krypto", COINS)):
        for name, sym in table.items():
            m = re.search(r"\b" + re.escape(name) + r"\b", e["title"])
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), kind, sym)
    return best[1:] if best else None


def series(kind, sym, since=None):
    """Kurse als [(Zeit, Kurs)], stündlich oder feiner."""
    if kind == "krypto":
        q = {"symbol": sym + "USDT", "interval": "15m", "limit": 1000}
        if since:
            q["startTime"] = int(since * 1000)
        return [(k[0] / 1000, float(k[1])) for k in json.loads(get(BINANCE + "/api/v3/klines?" + urllib.parse.urlencode(q)))]
    r = json.loads(get(f"{YAHOO}/v8/finance/chart/{urllib.parse.quote(sym.replace('.', '-'))}?range=1mo&interval=15m&includePrePost=true"))["chart"]["result"][0]
    return [(t, p) for t, p in zip(r["timestamp"], r["indicators"]["quote"][0]["open"]) if p]


def push(title, text, link, prio):
    if not TOPIC:
        return False
    body = {"topic": TOPIC, "title": title, "message": text, "priority": prio}
    if link:
        body["click"] = link
    get(NTFY, json.dumps(body).encode(), {"Content-Type": "application/json"})
    return True


def follow(d, now):
    """Kurs nach 1 Stunde, 1 Tag und 5 Tagen, jeweils im Vergleich zum Gesamtmarkt."""
    cache, steps = {}, (("h1", 3600), ("d1", 86400), ("d5", 5 * 86400))

    def at(kind, sym, t):
        key = (kind, sym)
        if key not in cache:
            try:
                cache[key] = series(kind, sym, now - 9 * 86400)
            except Exception:
                cache[key] = []
        return next((p for x, p in cache[key] if x >= t), None)

    for m in d["meldungen"]:
        if not m.get("p0") or now - m["t"] > 9 * 86400:
            continue
        ref = ("krypto", "BTC") if m["art"] == "krypto" else ("aktie", "SPY")
        for k, s in steps:
            if k in m or now < m["t"] + s:
                continue
            p, r0, r1 = at(m["art"], m["sym"], m["t"] + s), at(*ref, m["t"]), at(*ref, m["t"] + s)
            if p:
                m[k] = round(p / m["p0"] - 1, 5)
                if r0 and r1:
                    m[k + "x"] = round(p / m["p0"] - r1 / r0, 5)


def main():
    now = time.time()
    try:
        with open(DATA, encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        d = {"meldungen": [], "gesehen": [], "tag": "", "anzahl": 0}
    berlin = datetime.now(ZoneInfo("Europe/Berlin"))
    if d["tag"] != berlin.strftime("%Y-%m-%d"):
        d["tag"], d["anzahl"] = berlin.strftime("%Y-%m-%d"), 0
    seen, status, sent = set(d["gesehen"]), {}, 0
    for name, *urls in FEEDS:
        try:
            items = read(urls)
            status[name] = f"{len(items)} Meldungen gelesen"
        except Exception as ex:
            status[name] = f"nicht lesbar ({ex})"
            continue
        for e in items:
            uid = (e["link"] or e["title"])[:300]
            if uid in seen:
                continue
            seen.add(uid)
            d["gesehen"].append(uid)
            c = classify(e)
            if not c or not e["t"] or now - e["t"] > MAX_AGE:
                continue
            a = asset(e)
            m = {"t": int(now), "pub": int(e["t"]), "titel": e["title"][:220], "link": e["link"], "quelle": name, "kat": c[0], "name": c[1]}
            if a:
                m["art"], m["sym"] = a
                if any(x.get("sym") == a[1] and x["kat"] == c[0] and now - x["t"] < 6 * 3600 for x in d["meldungen"]):
                    continue  # dieselbe Nachricht aus zweiter Quelle
                try:
                    s = series(*a, now - 3 * 86400)
                    m["p0"] = s[-1][1]
                    before = [p for t, p in s if t <= e["t"] - 900]
                    if before:
                        m["schon"] = round(m["p0"] / before[-1] - 1, 5)  # schon gelaufen, bevor du es erfährst
                except Exception:
                    pass
            d["meldungen"].insert(0, m)
            if a and sent < PER_RUN and d["anzahl"] < PER_DAY:
                lines = [e["title"][:220]]
                if m.get("p0"):
                    lines.append(f"Kurs {m['p0']:.4g} $" + (f", seit der Meldung schon {m['schon'] * 100:+.1f} %".replace(".", ",") if "schon" in m else ""))
                lines += [HINT[c[0]], "Hinweis, keine Kaufempfehlung."]
                try:
                    if push(f"{a[1]}: {c[1]}", "\n".join(lines), e["link"], 3 if 7 <= berlin.hour < 22 else 2):
                        sent += 1
                        d["anzahl"] += 1
                        m["push"] = 1
                except Exception as ex:
                    status["Push"] = f"fehlgeschlagen ({why(ex)})"
    for label, a in (("Aktienkurse", ("aktie", "SPY")), ("Kryptokurse", ("krypto", "BTC"))):
        try:
            status[label] = f"{len(series(*a, now - 86400))} Kurse gelesen"
        except Exception as ex:
            status[label] = f"nicht lesbar ({why(ex)})"
    if os.environ.get("RADAR_TEST") == "1":  # nur beim Start von Hand
        try:
            if push("Marktwache: Test", "Der Radar läuft. Ab jetzt kommen hier Meldungen an.", "", 3):
                print("Test-Push gesendet")
        except Exception as ex:
            status["Push"] = f"fehlgeschlagen ({why(ex)})"
    follow(d, now)
    d["gesehen"], d["meldungen"] = d["gesehen"][-3000:], d["meldungen"][:KEEP]
    d["stand"], d["status"] = int(now), status
    if not TOPIC:
        status["Push"] = "aus, NTFY_TOPIC fehlt"
    os.makedirs(os.path.dirname(DATA) or ".", exist_ok=True)
    with open(DATA, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
    print(json.dumps(status, ensure_ascii=False), "gesendet:", sent)


if __name__ == "__main__":
    main()
