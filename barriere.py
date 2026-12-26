"""Wie oft wird das Ziel vor dem Stop erreicht? Gleicher Stop-Vorschlag wie in der App (15-Minuten-Kerzen),
Einstieg zur nächsten Kerze, höchstens 24 Stunden Haltedauer, Kosten der Spanne eingerechnet."""
import json, sys, urllib.parse
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from forschung import binance, lag, feats, tstat, BULL
from radar import YAHOO, get
def yahoo15(sym):
    r = json.loads(get(f"{YAHOO}/v8/finance/chart/{urllib.parse.quote(sym)}?range=60d&interval=15m"))["chart"]["result"][0]; q = r["indicators"]["quote"][0]
    a = np.array([[t * 1000, *(x if x else np.nan for x in v)] for t, *v in zip(r["timestamp"], q["open"], q["high"], q["low"], q["close"], q["volume"])], float)
    a[:, 5] = np.nan_to_num(a[:, 5]); return a[~np.isnan(a[:, 1:5]).any(1)][:-1]
def run(a, spr, step):
    t, o, h, l, c, v = a.T; n = len(c); W = 8
    hi = np.lib.stride_tricks.sliding_window_view(h, W).max(1); lo = np.lib.stride_tricks.sliding_window_view(l, W).min(1)
    up, dn = hi[1:] / c[:n - W] - 1, 1 - lo[1:] / c[:n - W]          # Ausschlag in den 8 Kerzen nach i
    _, F, K, y, sd, sc, P = feats(a, 8, 32, 192, 8); bull = np.any([P[p] for p in P if p in BULL], 0); bear = np.any([P[p] for p in P if p not in BULL], 0); trend = F["zl"]
    out = []
    for i in range(310, n - 98, step):
        s = max(np.quantile(np.concatenate([up[i - 300:i - W], dn[i - 300:i - W]]), .8), 3 * spr)
        for d in (1, -1):
            p = o[i + 1]; e = p * (1 + d * spr / 2); H, L, C = h[i + 1:i + 97], l[i + 1:i + 97], c[i + 1:i + 97]; S = p * (1 - d * s)
            hs = np.flatnonzero(L <= S if d > 0 else H >= S); ks = hs[0] if len(hs) else 999
            row = [t[i], d, sc[i] >= 2 if d > 0 else sc[i] <= -2, bull[i] if d > 0 else bear[i], d * trend[i] > .5]
            for rr in (2, 1):
                Z = p * (1 + d * s * rr); hz = np.flatnonzero(H >= Z if d > 0 else L <= Z); kz = hz[0] if len(hz) else 999
                x = S if ks <= kz and ks < 999 else Z if kz < 999 else C[-1]; g = d * (x * (1 - d * spr / 2) - e) / e / s
                row += [kz < ks, g > 0, g]
            out.append(row)
    return np.array(out, float)
G = {"Krypto, 12 Monate": ([s + "USDT" for s in ("BTC", "ETH", "SOL", "XRP", "DOGE", "LINK")], .003, 6), "Aktien, 60 Tage": (["NVDA", "TSLA", "AAPL", "AMD", "META", "PLTR", "COIN", "AMZN"], .0015, 1), "Öl, Gold, Indizes, Devisen, 60 Tage": (["BZ=F", "GC=F", "NQ=F", "^GDAXI", "EURUSD=X"], .0006, 1), "Nur Öl, 60 Tage": (["BZ=F"], .001, 1)}
R = {}
for g, (syms, spr, step) in G.items():
    D = []
    for s in syms:
        try: D.append(run(binance(s, "15m", 900000, 365 * 96) if s.endswith("USDT") else yahoo15(s), spr, step))
        except Exception as ex: print(s, repr(ex))
    A = np.concatenate(D); r = {}
    for nm, m in {"jeder Einstieg": A[:, 0] > 0, "Signal der App": A[:, 2] > 0, "Kerzenmuster": A[:, 3] > 0, "mit dem Trend": A[:, 4] > 0}.items():
        B = A[m]; r[nm] = {"n": len(B)}
        for j, rr in ((5, "2:1"), (8, "1:1")): r[nm][rr] = {"ziel": round(B[:, j].mean() * 100, 1), "plus": round(B[:, j + 1].mean() * 100, 1), "r": round(B[:, j + 2].mean(), 3), "t": round(tstat(B[:, j + 2], B[:, 0] // 864e5), 1)}
    R[g] = r; print(g); [print("  ", k, v) for k, v in r.items()]
json.dump(R, open(sys.argv[1], "w"), ensure_ascii=False)
