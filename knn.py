"""Nachbau der 'Pattern Memory'-Idee aus einem Video: 6 letzte 5-Minuten-Bewegungen, 40 ähnlichste
Momente der vorigen 80 Tage, Handel nur bei klarer Mehrheit. Geprüft an den 180 Tagen danach."""
import json, sys, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from forschung import binance, lag, ma, tstat
COINS = ["BTC", "ETH", "SOL", "AVAX", "LINK", "DOGE", "SUI", "XRP"]
TEST, LIB, DAY, K, H = 180, 80, 288, 40, 6
def prep(a):
    lr = np.log(a[:, 4]); r = lr - lag(lr, 1); sd = np.maximum(np.sqrt(ma(r ** 2, DAY)), 1e-6)
    X = np.stack([r / sd] + [lag(r / sd, i) for i in range(1, 6)], 1); y = np.full(len(lr), np.nan); y[:-H] = lr[H:] - lr[:-H]
    return a[:, 0], np.clip(X, -6, 6), y
with ThreadPoolExecutor(3) as ex:
    raw = list(ex.map(lambda c: prep(binance(c + "USDT", "5m", 300000, (TEST + LIB + 3) * DAY)), COINS))
T = np.concatenate([r[0] for r in raw]); X = np.concatenate([r[1] for r in raw]).astype(np.float32); Y = np.concatenate([r[2] for r in raw])
C = np.concatenate([np.full(len(r[0]), i) for i, r in enumerate(raw)]); ok = ~np.isnan(X).any(1) & ~np.isnan(Y); T, X, Y, C = T[ok], X[ok], Y[ok], C[ok]
end = T.max(); P, D, R, G, S = [], [], [], [], []
for d in range(TEST, 0, -1):
    t0 = end - d * 864e5; li = (T < t0 - H * 3e5) & (T >= t0 - LIB * 864e5); q = (T >= t0) & (T < t0 + 864e5)
    if q.sum() < 100: continue
    L, Q, yl = X[li], X[q], Y[li]; n2 = (L ** 2).sum(1)
    for b in range(0, len(Q), 256):
        A = Q[b:b + 256]; dist = np.maximum((A ** 2).sum(1)[:, None] + n2 - 2 * A @ L.T, 0); i = np.argpartition(dist, K, 1)[:, :K]
        ds = np.sqrt(np.take_along_axis(dist, i, 1)); w = np.exp(-ds ** 2) + 1e-12; P.append((w * (yl[i] > 0)).sum(1) / w.sum(1)); D.append(ds.mean(1))
    R.append(Y[q]); G.append(np.full(q.sum(), d)); S.append(C[q])
P, D, R, G = map(np.concatenate, (P, D, R, G)); out = {"faelle": len(P), "tage": int(len(np.unique(G))), "hoch_normal": round(float((R > 0).mean()), 4)}
for nm, g in (("wie im Video", .12), ("strenger", .2), ("sehr streng", .3)):
    m = (D <= 1.4) & (np.abs(P - .5) >= g); s = np.sign(P[m] - .5); z = s * R[m]
    if m.sum() < 30: continue
    out[nm] = {"signale": int(m.sum()), "anteil": round(float(m.mean()), 3), "richtig": round(float((z > 0).mean()), 4), "brutto_bp": round(float(z.mean() * 1e4), 2), "t": round(tstat(z, G[m]), 2), "netto_bp_4": round(float(z.mean() * 1e4 - 4), 2), "netto_bp_9": round(float(z.mean() * 1e4 - 9), 2)}
json.dump(out, open(sys.argv[1], "w"), ensure_ascii=False); print(json.dumps(out, ensure_ascii=False))
