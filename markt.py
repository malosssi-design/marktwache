"""Aktuelle Lage je Markt: Kurs, Bewegung, Nachrichten, Punktwert und Schwankungsspanne für 1 Woche.
Reine Rechenregeln, keine KI. Jede Einschätzung wird notiert und nach 7 Tagen nachgeprüft."""
import json, math, os, re, sys, time, urllib.parse
from datetime import datetime, timezone
from radar import YAHOO, JUNK, get, parse, why

M = [("Welt-Aktien", "URTH", "Breite Märkte", "msci world|global stocks|world stocks"), ("S&P 500", "SPY", "Breite Märkte", "s&p|wall street|stocks|stock market"),
     ("Nasdaq 100", "QQQ", "Breite Märkte", "nasdaq|tech stocks|qqq"), ("DAX", "^GDAXI", "Breite Märkte", "dax|german stocks|european (stocks|shares)"),
     ("Bitcoin", "BTC-USD", "Krypto", "bitcoin|btc"), ("Ethereum", "ETH-USD", "Krypto", "ethereum|ether|eth"), ("Solana", "SOL-USD", "Krypto", "solana|sol"),
     ("XRP", "XRP-USD", "Krypto", "xrp|ripple"), ("BNB", "BNB-USD", "Krypto", "bnb|binance"), ("Cardano", "ADA-USD", "Krypto", "cardano|ada"),
     ("Dogecoin", "DOGE-USD", "Krypto", "dogecoin|doge"), ("Chainlink", "LINK-USD", "Krypto", "chainlink"),
     ("Gold", "GC=F", "Rohstoffe", "gold|bullion"), ("Silber", "SI=F", "Rohstoffe", "silver"), ("Öl (Brent)", "BZ=F", "Rohstoffe", "oil|brent|crude|opec|hormuz"),
     ("Kupfer", "HG=F", "Rohstoffe", "copper")]
M += [("Euro/Dollar", "EURUSD=X", "Devisen", "euro|eur/usd|ecb|dollar"), ("Pfund/Dollar", "GBPUSD=X", "Devisen", "pound|sterling|gbp/usd|bank of england"),
      ("Dollar/Yen", "USDJPY=X", "Devisen", "yen|usd/jpy|bank of japan|boj")]
M += [(n, s, "Aktien USA", k or n.lower()) for n, s, k in [("Nvidia", "NVDA", ""), ("Tesla", "TSLA", ""), ("Apple", "AAPL", ""), ("Amazon", "AMZN", ""), ("Microsoft", "MSFT", ""),
      ("Alphabet", "GOOGL", "alphabet|google"), ("Meta", "META", ""), ("AMD", "AMD", ""), ("Intel", "INTC", ""), ("Palantir", "PLTR", ""), ("Coinbase", "COIN", ""), ("Netflix", "NFLX", ""),
      ("Boeing", "BA", ""), ("Pfizer", "PFE", ""), ("Exxon", "XOM", "exxon ?mobil|exxon"), ("Lockheed", "LMT", ""), ("Disney", "DIS", ""), ("PayPal", "PYPL", ""), ("Strategy", "MSTR", "microstrategy|mstr|strategy \\(|saylor"), ("Robinhood", "HOOD", ""), ("Super Micro", "SMCI", "super ?micro|smci"), ("GameStop", "GME", "")]]
M += [(n, s, "Aktien Deutschland", k or n.lower()) for n, s, k in [("SAP", "SAP.DE", ""), ("Siemens", "SIE.DE", ""), ("Allianz", "ALV.DE", ""), ("Rheinmetall", "RHM.DE", ""),
      ("Telekom", "DTE.DE", "deutsche telekom"), ("BMW", "BMW.DE", ""), ("Volkswagen", "VOW3.DE", "volkswagen|vw"), ("Mercedes", "MBG.DE", ""), ("Airbus", "AIR.DE", ""), ("Infineon", "IFX.DE", "")]]
FEED = os.environ.get("RADAR_YNEWS", "https://feeds.finance.yahoo.com/rss/2.0/headline")
GOOD = re.compile(r"\b(surges?|soars?|jumps?|rall(y|ies)|gains?|rises?|climbs?|beats?|tops|upgrades?d?|record high|wins?|approv(al|es|ed)|strong|boosts?|raises? (guidance|forecast|target)|bullish|buyback|breakthrough)\b", re.I)
BAD = re.compile(r"\b(plunges?|sinks?|tumbles?|falls?|drops?|slides?|slumps?|loss(es)?|miss(es)?|downgrades?d?|cuts?|lawsuit|sued?|probe|recalls?|bearish|warns?|warning|weak|crash(es)?|hack(ed)?|layoffs?|tariffs?|ban(s|ned)?|sell-?off)\b", re.I)
WEEK = 7 * 86400


def quote(sym):
    r = json.loads(get(f"{YAHOO}/v8/finance/chart/{urllib.parse.quote(sym)}?range=3mo&interval=1d"))["chart"]["result"][0]
    meta, off = r["meta"], r["meta"].get("gmtoffset", 0)
    now, t = float(meta["regularMarketPrice"]), int(meta["regularMarketTime"])
    dy = lambda x: datetime.fromtimestamp(x + off, timezone.utc).date()
    q = r["indicators"]["quote"][0]
    k = [[a, b, c, p] for a, b, c, p in zip(q["open"], q["high"], q["low"], q["close"]) if a and b and c and p]
    past = [p for x, p in zip(r["timestamp"], q["close"]) if p and dy(x) < dy(t)]
    if len(past) < 25 or now <= 0:
        raise ValueError("zu wenig Kurse")
    return past, now, t, meta.get("currency", ""), k[-40:]


def headlines(sym, key, now):
    rx, out = re.compile(r"\b(" + key + r")\b", re.I), []
    for e in parse(get(FEED + "?" + urllib.parse.urlencode({"s": sym, "region": "US", "lang": "en-US"}))):
        if e["t"] and now - e["t"] < 3 * 86400 and rx.search(e["title"]) and not JUNK.search(e["title"]):
            g, b = bool(GOOD.search(e["title"])), bool(BAD.search(e["title"]))
            out.append({"x": e["title"][:180], "l": e["link"], "t": int(e["t"]), "s": g - b})
    return sorted(out, key=lambda x: -x["t"])[:8]


def rate(past, p, crypto, news):
    """Punkte aus aktuellen Fakten. z = Bewegung gemessen an der üblichen Schwankung."""
    c = past + [p]
    rets = [math.log(b / a) for a, b in zip(past[-41:], past[-40:])]
    sd = max(1e-4, (sum(x * x for x in rets) / len(rets)) ** .5)
    n1, n2 = (7, 30) if crypto else (5, 21)
    ch = lambda n: p / c[-1 - n] - 1
    z = lambda n: math.log(p / c[-1 - n]) / (sd * n ** .5)
    pts, whyl = 0, []
    for n, name in ((n2, "Monat"), (n1, "Woche")):
        v = 1 if z(n) > .5 else -1 if z(n) < -.5 else 0
        pts += v
        whyl.append([v, f"{name}: " + ("deutlich gestiegen" if v > 0 else "deutlich gefallen" if v < 0 else "kaum verändert")])
    s = sum(x["s"] for x in news)
    v = 1 if s >= 2 else -1 if s <= -2 else 0
    pts += v
    whyl.append([v, f"Nachrichten (3 Tage): {sum(x['s'] > 0 for x in news)} gute, {sum(x['s'] < 0 for x in news)} schlechte" if news else "Keine passenden Nachrichten"])
    if abs(z(1)) > 2.5:
        v = -1 if z(1) > 0 else 1
        pts += v
        whyl.append([v, "Heute ungewöhnlich stark " + ("gestiegen, Rücksetzer möglich" if v < 0 else "gefallen, Erholung möglich")])
    w = 1.28 * sd * n1 ** .5
    return {"d": round(ch(1), 5), "wk": round(ch(n1), 5), "mo": round(ch(n2), 5), "pkt": pts, "sig": "Kaufen" if pts >= 2 else "Verkaufen" if pts <= -2 else "Abwarten",
            "warum": whyl, "lo": p * math.exp(-w), "hi": p * math.exp(w)}


def load(p, d):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return d


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else "data"
    now, path, lpath = time.time(), base + "/markt.json", base + "/prognosen.json"
    old, log = load(path, {}), load(lpath, [])
    prev = {x["sym"]: x for x in old.get("m", [])}
    fresh = now - old.get("news_stand", 0) > 3000
    out, err, nerr = [], {}, 0
    for n, sym, art, key in M:
        try:
            past, p, t, cur, k = quote(sym)
        except Exception as ex:
            err[n] = str(ex) if isinstance(ex, ValueError) else why(ex)
            if sym in prev:
                out.append(prev[sym])
            continue
        news = prev.get(sym, {}).get("news", [])
        if fresh:
            try:
                news = headlines(sym, key, now)
            except Exception:
                nerr += 1
        news = [x for x in news if now - x["t"] < 3 * 86400]
        r5 = lambda x: float(f"{x:.6g}")
        r = rate(past, p, art == "Krypto", news)
        r["lo"], r["hi"] = r5(r["lo"]), r5(r["hi"])
        out.append({"n": n, "sym": sym, "art": art, "w": cur, "p": r5(p), "t": t, **r, "news": news, "k": [[r5(x) for x in y] for y in k], "c": [r5(x) for x in past[-30:]] + [r5(p)]})
        time.sleep(.15)
    if not out or len(err) == len(M):
        print("keine Kurse", err)
        return
    try:
        fx = quote("EURUSD=X")[1]
    except Exception:
        fx = old.get("fx")
    # Einmal am Tag alle Einschätzungen notieren, nach 7 Tagen auswerten
    day, P = datetime.now(timezone.utc).strftime("%Y-%m-%d"), {x["sym"]: x for x in out if x["n"] not in err}
    if not any(x["tag"] == day for x in log):
        log.append({"tag": day, "t": int(now), "m": {s: [x["p"], x["sig"], x["lo"], x["hi"]] for s, x in P.items()}})
    for e in log:
        if "nach" not in e and now - e["t"] >= WEEK:
            e["nach"] = {s: P[s]["p"] for s in e["m"] if s in P}
    log = log[-200:]
    b, hit, tot = {k: [] for k in ("Kaufen", "Abwarten", "Verkaufen")}, 0, 0
    for e in log:
        rs = {s: q / e["m"][s][0] - 1 for s, q in e.get("nach", {}).items()}
        if rs:
            avg = sum(rs.values()) / len(rs)
            for s, r in rs.items():
                b[e["m"][s][1]].append(r - avg)
                tot += 1
                hit += e["m"][s][2] <= e["nach"][s] <= e["m"][s][3]
    bil = {k: [len(v), round(sum(v) / len(v), 5) if v else None] for k, v in b.items()}
    res = {"stand": int(now), "news_stand": int(now) if fresh else old.get("news_stand", 0), "fx": fx, "fehler": err, "seit": log[0]["t"], "bilanz": bil, "spanne": [tot, round(hit / tot, 4) if tot else None], "m": out}
    for p, d in ((path, res), (lpath, log)):
        with open(p, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
    print(len(out), "Märkte, Fehler:", err, "Nachrichtenfehler:", nerr)


if __name__ == "__main__":
    main()
