"""Signale aus Tageskursen: eine feste Trendregel, pro Markt an bis zu 10 Jahren geprüft.
Kaufen/Verkaufen erscheint nur, wenn die Regel in BEIDEN Hälften der Vergangenheit geholfen hat."""
import json, os, sys, time, urllib.parse
from datetime import datetime, timezone
from radar import YAHOO, get, push, why

MARKETS = [("Welt-Aktien (ETF)", "URTH", "ETF"), ("S&P 500 (ETF)", "SPY", "ETF"), ("Nasdaq 100 (ETF)", "QQQ", "ETF"), ("DAX", "^GDAXI", "ETF"),
           ("Gold", "GC=F", "Rohstoff"), ("Silber", "SI=F", "Rohstoff"), ("Rohöl Brent", "BZ=F", "Rohstoff"), ("Kupfer", "HG=F", "Rohstoff"),
           ("Bitcoin", "BTC-USD", "Krypto"), ("Ethereum", "ETH-USD", "Krypto"), ("Solana", "SOL-USD", "Krypto"), ("XRP", "XRP-USD", "Krypto"),
           ("BNB", "BNB-USD", "Krypto"), ("Cardano", "ADA-USD", "Krypto"), ("Dogecoin", "DOGE-USD", "Krypto"), ("Chainlink", "LINK-USD", "Krypto")] + [
    (n, s, "Aktie") for n, s in [("Nvidia", "NVDA"), ("Tesla", "TSLA"), ("Apple", "AAPL"), ("Amazon", "AMZN"), ("Microsoft", "MSFT"), ("Alphabet", "GOOGL"),
     ("Meta", "META"), ("AMD", "AMD"), ("Intel", "INTC"), ("Palantir", "PLTR"), ("Coinbase", "COIN"), ("Netflix", "NFLX"), ("Boeing", "BA"), ("Pfizer", "PFE"),
     ("Exxon", "XOM"), ("Lockheed Martin", "LMT"), ("Disney", "DIS"), ("PayPal", "PYPL"), ("SAP", "SAP.DE"), ("Siemens", "SIE.DE"), ("Allianz", "ALV.DE"),
     ("Rheinmetall", "RHM.DE"), ("Telekom", "DTE.DE"), ("BMW", "BMW.DE"), ("Volkswagen", "VOW3.DE"), ("Mercedes", "MBG.DE"), ("Airbus", "AIR.DE"), ("Infineon", "IFX.DE")]]
COST, FAST, SLOW, MIN = .0015, 50, 200, 900


def daily(sym):
    r = json.loads(get(f"{YAHOO}/v8/finance/chart/{urllib.parse.quote(sym)}?range=10y&interval=1d"))["chart"]["result"][0]
    ind = r["indicators"]
    adj = (ind.get("adjclose") or [{}])[0].get("adjclose") or ind["quote"][0]["close"]
    today, out = datetime.now(timezone.utc).date(), {}
    for t, p, raw in zip(r["timestamp"], adj, ind["quote"][0]["close"]):
        d = datetime.fromtimestamp(t + r["meta"].get("gmtoffset", 0), timezone.utc).date()
        if p and raw and p > 0 and d < today:  # nur abgeschlossene Tage
            out[d] = (t, p, raw)
    return [out[d] for d in sorted(out)], r["meta"].get("currency", "")


def states(c):
    """1 = Trend auf, -1 = Trend ab, 0 = gemischt; dazu die daraus folgende Haltung (bleibt, bis sie dreht)."""
    s, pos, cur = [], [], 0
    pre = [0]
    for x in c:
        pre.append(pre[-1] + x)
    for i in range(len(c)):
        if i < SLOW:
            s.append(0), pos.append(0)
            continue
        f, l = (pre[i + 1] - pre[i + 1 - FAST]) / FAST, (pre[i + 1] - pre[i + 1 - SLOW]) / SLOW
        v = 1 if c[i] > f > l else -1 if c[i] < l and f < l else 0
        cur = v or cur
        s.append(v), pos.append(cur)
    return s, pos


def run(c, pos, a, b):
    """Rendite pro Jahr und tiefster Rückgang. Gehandelt wird erst einen Tag nach dem Signal."""
    def path(w):
        e = pk = 1.0
        dd = 0.0
        for i in range(a, b):
            h, h0 = w(i), w(i - 1)
            e *= 1 + h * (c[i] / c[i - 1] - 1) - COST * abs(h - h0)
            pk = max(pk, e)
            dd = max(dd, 1 - e / pk)
        return e, dd
    y = (b - a) / PER
    (r, rd), (h, hd) = path(lambda i: 1 if pos[i - 2] > 0 else 0), path(lambda i: 1)
    return r ** (1 / y) - 1, rd, h ** (1 / y) - 1, hd


def helped(x):
    r, rd, h, hd = x
    return r >= h or (h > 0 and r >= .7 * h and rd <= .7 * hd)


def analyse(name, sym, art):
    global PER
    PER = 365 if art == "Krypto" else 252
    rows, cur = daily(sym)
    c = [x[1] for x in rows]
    if len(c) < MIN:
        raise ValueError("zu wenig Tage")
    s, pos = states(c)
    a, n = SLOW + 2, len(c)
    mid = (a + n) // 2
    h1, h2, full = run(c, pos, a, mid), run(c, pos, mid, n), run(c, pos, a, n)
    ok = helped(h1) and helped(h2)
    F = 63 if art != "Krypto" else 91
    allx = [c[i + F] > c[i] for i in range(a, n - F)]
    same = [c[i + F] > c[i] for i in range(a, n - F) if pos[i] == pos[-1]]
    k = n - 1
    while k > 0 and pos[k - 1] == pos[-1]:
        k -= 1
    base = "Kaufen" if s[-1] > 0 else "Halten" if pos[-1] > 0 else "Verkaufen"
    step = c[-130:]
    r4 = lambda x: round(x, 4)
    return {"n": name, "sym": sym, "art": art, "sig": base if ok else "Abwarten", "roh": base, "ok": ok, "seit": rows[k][0], "p": round(rows[-1][2], 6), "w": cur,
            "t": rows[-1][0], "jahre": round((n - a) / PER, 1), "regel": r4(full[0]), "regel_dd": r4(full[1]), "halten": r4(full[2]), "halten_dd": r4(full[3]),
            "h1": helped(h1), "h2": helped(h2), "hoeher": r4(sum(same) / len(same)) if same else None, "normal": r4(sum(allx) / len(allx)),
            "c": [float(f"{x / step[-1] * rows[-1][2]:.5g}") for x in step]}


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "data/signale.json"
    try:
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
    except FileNotFoundError:
        old = {"stand": 0, "m": []}
    if time.time() - old["stand"] < 6 * 3600 and os.environ.get("RADAR_TEST") != "1":
        return
    res, err = [], {}
    for m in MARKETS:
        try:
            res.append(analyse(*m))
        except Exception as ex:
            err[m[0]] = str(ex) if isinstance(ex, ValueError) else why(ex)
        time.sleep(.5)
    if not res:
        print("keine Kurse", err)
        return
    was = {x["n"]: x["sig"] for x in old["m"]}
    ch = [f"{x['n']}: {was[x['n']]} → {x['sig']}" for x in res if x["n"] in was and was[x["n"]] != x["sig"]]
    if ch:
        try:
            push("Neue Signale", "\n".join(ch[:12]) + "\nErgebnis einer festen Regel, keine Anlageberatung.", "", 3)
        except Exception as ex:
            err["Push"] = why(ex)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"stand": int(time.time()), "fehler": err, "m": res}, f, ensure_ascii=False, separators=(",", ":"))
    print(len(res), "Märkte,", err)


if __name__ == "__main__":
    main()
