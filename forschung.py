"""Prüft, ob Punktwert, Kerzenmuster und Zusatzquellen Kurse vorhersagen. Immer nur mit Daten,
die zum jeweiligen Zeitpunkt bekannt waren (lernen auf der Vergangenheit, prüfen auf der Zeit danach)."""
import json, sys, time, urllib.parse
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from radar import YAHOO, BINANCE, get
from markt import M

def yahoo(sym):
    r = json.loads(get(f"{YAHOO}/v8/finance/chart/{urllib.parse.quote(sym)}?range=10y&interval=1d"))["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    a = np.array([[t // 86400, *(x if x else np.nan for x in v)] for t, *v in zip(r["timestamp"], q["open"], q["high"], q["low"], q["close"], q["volume"])], float)
    a = a[~np.isnan(a[:, 1:5]).any(1)]
    return a[:-1]

def binance(sym, iv, ms, n):
    out, t = [], int(time.time() * 1000) - n * ms
    while True:
        k = json.loads(get(f"{BINANCE}/api/v3/klines?symbol={sym}&interval={iv}&limit=1000&startTime={t}"))
        out += [[x[0], *map(float, x[1:6])] for x in k]
        if len(k) < 1000: break
        t = k[-1][0] + 1
    return np.array(out[:-1])

def lag(x, n):
    y = np.full(len(x), np.nan); y[n:] = x[:-n]; return y
def ma(x, n):
    c = np.cumsum(np.insert(np.nan_to_num(x), 0, 0)); y = np.full(len(x), np.nan); y[n - 1:] = (c[n:] - c[:-n]) / n; return y

def patterns(o, h, l, c, sd):
    b, r = c - o, np.maximum(h - l, 1e-12); up, lo = h - np.maximum(o, c), np.minimum(o, c) - l
    o1, c1, b1, b2, o2, c2 = lag(o, 1), lag(c, 1), lag(b, 1), lag(b, 2), lag(o, 2), lag(c, 2)
    fall, rise = c1 < lag(c, 6), c1 > lag(c, 6); big = np.abs(b) > .6 * r
    return {"Hammer": (lo > 2 * np.abs(b)) & (up < .3 * r) & fall & (np.abs(b) > .05 * r), "Sternschnuppe": (up > 2 * np.abs(b)) & (lo < .3 * r) & rise & (np.abs(b) > .05 * r),
            "Bullish Engulfing": (b > 0) & (b1 < 0) & (c >= o1) & (o <= c1) & fall, "Bearish Engulfing": (b < 0) & (b1 > 0) & (c <= o1) & (o >= c1) & rise,
            "Morgenstern": (b2 < 0) & (np.abs(b1) < .4 * np.abs(b2)) & (b > 0) & (c > (o2 + c2) / 2) & fall, "Abendstern": (b2 > 0) & (np.abs(b1) < .4 * np.abs(b2)) & (b < 0) & (c < (o2 + c2) / 2) & rise,
            "Drei weiße Soldaten": big & (b > 0) & (b1 > 0) & (b2 > 0) & lag(big.astype(float), 1).astype(bool), "Drei schwarze Krähen": big & (b < 0) & (b1 < 0) & (b2 < 0) & lag(big.astype(float), 1).astype(bool)}
BULL = {"Hammer", "Bullish Engulfing", "Morgenstern", "Drei weiße Soldaten"}

def feats(a, n1, n2, n3, H, short=False):
    t, o, h, l, c, v = a.T; lr = np.log(c); r1 = lr - lag(lr, 1); sd = np.sqrt(ma(r1 ** 2, 40)); sd = np.maximum(sd, 1e-6)
    z = lambda n: (lr - lag(lr, n)) / (sd * n ** .5)
    g, d = ma(np.maximum(r1, 0), 14), ma(np.maximum(-r1, 0), 14); rng = np.maximum(h - l, 1e-12)
    F = {"z1": z(1), "zk": z(n1), "zm": z(n2), "zl": z(n3), "rsi": (g / np.maximum(g + d, 1e-12) - .5) * 4, "ma": (lr - np.log(ma(c, n2 * 2))) / (sd * (n2 * 2) ** .5), "vol": np.log(sd / np.sqrt(ma(r1 ** 2, 200)))}
    vm = ma(v, 20); P = patterns(o, h, l, c, sd)
    K = {"koerper": (c - o) / rng, "lage": (c - l) / rng * 2 - 1, "umsatz": np.clip(np.log(np.maximum(v, 1) / np.maximum(vm, 1)), -3, 3) * np.sign(c - o), **{k: x.astype(float) for k, x in P.items()}}
    fwd = np.full(len(c), np.nan); fwd[:-H] = lr[H:] - lr[:-H]
    score = (z(n2) > .5) * 1 - (z(n2) < -.5) + (z(n1) > .5) * 1 - (z(n1) < -.5) - (z(1) > 2.5) * 1 + (z(1) < -2.5)
    return t, F, K, fwd, sd, score, P

def tstat(x, grp):
    """Mittelwert je Zeitblock, damit gleichzeitige Bewegungen nicht mehrfach zählen."""
    u, i = np.unique(grp, return_inverse=True); m = np.bincount(i, x) / np.bincount(i)
    return float(m.mean() / (m.std(ddof=1) / len(m) ** .5)) if len(m) > 5 else 0.0

def summ(sel, sgn, y, base, grp, cost):
    if sel.sum() < 30: return None
    q = sgn * y[sel]; ex = sgn * (y[sel] - base[sel])
    return {"n": int(sel.sum()), "richtig": round(float((q > 0).mean()), 4), "normal": round(float((sgn * y > 0).mean()), 4), "vorteil": round(float(ex.mean()), 5), "t": round(tstat(ex, grp[sel]), 2), "netto": round(float(q.mean() - cost), 5)}

def study(D, H, cost, folds, block, label):
    names = list(D); T = np.concatenate([D[k]["t"] for k in names]); y = np.concatenate([D[k]["y"] for k in names]); sd = np.concatenate([D[k]["sd"] for k in names]); sc = np.concatenate([D[k]["score"] for k in names])
    A = np.concatenate([np.full(len(D[k]["t"]), i) for i, k in enumerate(names)]); grp = T // block
    good = ~np.isnan(y); res = {}
    base = np.zeros(len(y))
    for i in range(len(names)):
        m = (A == i) & good; base[A == i] = y[m].mean()
    X = {s: np.stack([np.concatenate([D[k]["X"][s][f] for k in names]) for f in D[names[0]]["X"][s]], 1) for s in ("preis", "kerzen", "quellen")}
    for s in X: good &= ~np.isnan(X[s]).any(1)
    res["Punktwert"] = {"Kaufen": summ(good & (sc >= 2), 1, y, base, grp, cost), "Verkaufen": summ(good & (sc <= -2), -1, y, base, grp, cost)}
    pats = {}
    for p in D[names[0]]["P"]:
        m = np.concatenate([D[k]["P"][p] for k in names]).astype(bool) & good; pats[p] = summ(m, 1 if p in BULL else -1, y, base, grp, cost)
    res["Muster"] = pats
    edges = np.quantile(T[good], np.linspace(.4, 1, folds + 1)); gap = H * D[names[0]]["dt"]
    for nm, parts in {"Nur Kurs": ["preis"], "Kurs + Kerzen": ["preis", "kerzen"], "Kurs + Kerzen + Quellen": ["preis", "kerzen", "quellen"]}.items():
        Z = np.concatenate([X[p] for p in parts], 1); pred = np.full(len(y), np.nan); hi = np.full(len(y), np.nan); lo = hi.copy(); tz = np.clip(y / (sd * H ** .5), -4, 4)
        for a, b in zip(edges[:-1], edges[1:]):
            tr, te = good & (T < a - gap), good & (T >= a) & (T < b)
            mu, s = Z[tr].mean(0), Z[tr].std(0) + 1e-9; Q = np.clip((Z[tr] - mu) / s, -5, 5); m0 = tz[tr].mean()
            w = np.linalg.solve(Q.T @ Q + .02 * len(Q) * np.eye(Q.shape[1]), Q.T @ (tz[tr] - m0)); ptr = Q @ w
            pred[te] = np.clip((Z[te] - mu) / s, -5, 5) @ w; hi[te], lo[te] = np.quantile(ptr, .9), np.quantile(ptr, .1)
        ok = ~np.isnan(pred); ic = [np.corrcoef(pred[m], tz[m])[0, 1] for g in np.unique(grp[ok]) if (m := ok & (grp == g)).sum() > 20]
        res[nm] = {"Kaufen": summ(ok & (pred > hi), 1, np.where(ok, y, np.nan) if False else y, base, grp, cost), "Verkaufen": summ(ok & (pred < lo), -1, y, base, grp, cost), "korrelation": round(float(np.corrcoef(pred[ok], tz[ok])[0, 1]), 4)}
    res["zeit"] = [int(T[good].min()), int(T[good].max())]; res["faelle"] = int(good.sum()); print(label, json.dumps(res, ensure_ascii=False)); return res

def main():
    out = {}
    vix = yahoo("^VIX"); vt, vc = vix[:, 0], np.log(vix[:, 4]); vz = vc - ma(vc, 250)
    fg = json.loads(get("https://api.alternative.me/fng/?limit=0"))["data"]; ft = np.array([int(x["timestamp"]) // 86400 for x in fg])[::-1]; fv = np.array([float(x["value"]) for x in fg])[::-1] / 50 - 1
    at = lambda T, t, v, lagd=1: np.where((i := np.searchsorted(t, T - lagd, "right") - 1) >= 0, v[np.maximum(i, 0)], np.nan)
    groups = {"Krypto": {}, "Aktien und Rohstoffe": {}}
    for n, sym, art, _ in M:
        try: a = yahoo(sym)
        except Exception as ex: print(n, ex); continue
        c = art == "Krypto"; H = 7 if c else 5; t, F, K, y, sd, sc, P = feats(a, H, 30 if c else 21, 180 if c else 126, H)
        q = {"vix": at(t, vt, vz), "vixd": at(t, vt, vc - lag(vc, 5))}
        if c: q["angst"] = at(t, ft, fv)
        groups["Krypto" if c else "Aktien und Rohstoffe"][n] = dict(t=t, y=y, sd=sd, score=sc, P=P, X={"preis": F, "kerzen": K, "quellen": q}, dt=1)
    out["1 Woche, Aktien und Rohstoffe"] = study(groups["Aktien und Rohstoffe"], 5, .002, 6, 7, "Tag Aktien")
    out["1 Woche, Krypto"] = study(groups["Krypto"], 7, .003, 6, 7, "Tag Krypto")
    coins = [s.replace("-USD", "USDT") for _, s, a, _ in M if a == "Krypto"]
    for iv, ms, n, H, lab in (("15m", 9e5, 365 * 96, 8, "2 Stunden, Krypto (15-Minuten-Kerzen)"), ("1h", 36e5, 730 * 24, 6, "6 Stunden, Krypto (1-Stunden-Kerzen)")):
        with ThreadPoolExecutor(3) as ex: raw = dict(zip(coins, ex.map(lambda s: binance(s, iv, int(ms), n), coins)))
        b = raw["BTCUSDT"]; blr = np.log(b[:, 4]); D = {}
        for s, a in raw.items():
            t, F, K, y, sd, sc, P = feats(a, 8, 32, 192, H); i = np.searchsorted(b[:, 0], t); i = np.minimum(i, len(b) - 1)
            hr = (t / 36e5) % 24 * np.pi / 12
            q = {"btc1": (blr - lag(blr, 1))[i] / sd, "btc4": (blr - lag(blr, 4))[i] / sd / 2, "std_s": np.sin(hr), "std_c": np.cos(hr), "angst": at(t // 864e5, ft, fv)}
            D[s] = dict(t=t, y=y, sd=sd, score=sc, P=P, X={"preis": F, "kerzen": K, "quellen": q}, dt=ms)
        out[lab] = study(D, H, .002, 8, 864e5, iv)
    json.dump(out, open(sys.argv[1], "w", encoding="utf-8"), ensure_ascii=False)
if __name__ == "__main__":
    main()
