"""Yay geometrisi ve formülleri (docs/TASARIM.md §2).

* Formüller: ``coil_rate``, ``torsion_rate``, ``leaf_rate``.
* Ağdan tanıma: ``fit_coil`` (helezon tel), ``fit_strip`` (ince şerit / yaprak yay).
* SOLIDWORKS ipuçları: ``centerline_from_hints`` / ``sweep_info`` (süpürme yolu + profil).
* Her karede: ``coil_metrics`` (boy, iç/dış çap; vektörel, ~0,1 ms / 300 nokta).
* Otomatik rol: ``auto_role``.
* Üreteçler (örnek model ve testler için): ``coil_centerline``, ``torsion_centerline``,
  ``tube_mesh``, ``strip_mesh``.

Tüm uzunluklar metre. pychrono kullanılmaz.
"""
from __future__ import annotations

import math
import re
from collections import deque

import numpy as np

MATERIALS = {
    "yay_celigi": {"ad": "Yay çeliği", "E": 2.06e11, "G": 7.93e10, "density": 7850},
    "paslanmaz": {"ad": "Paslanmaz çelik (AISI 302)", "E": 1.93e11, "G": 6.9e10, "density": 7920},
    "pirinc": {"ad": "Pirinç", "E": 1.03e11, "G": 3.8e10, "density": 8500},
    "fosfor_bronz": {"ad": "Fosfor bronzu", "E": 1.03e11, "G": 4.3e10, "density": 8860},
    "pom": {"ad": "POM plastik", "E": 2.8e9, "G": 1.0e9, "density": 1410},
}
DEFAULT_MATERIAL = "yay_celigi"
TWO_PI = 2.0 * math.pi


# ---------------------------------------------------------------------------
# Formüller
# ---------------------------------------------------------------------------
def coil_rate(G, d, D, n_active) -> float:
    """Helezon basma/çekme yayı direngenliği, N/m: k = G d^4 / (8 D^3 n)."""
    n_active = max(float(n_active), 1e-9)
    return float(G) * float(d) ** 4 / (8.0 * float(D) ** 3 * n_active)


def torsion_rate(E, d, D, n) -> float:
    """Burulma (mandal) yayı açısal direngenliği, N·m/rad: k = E d^4 / (64 D n)."""
    n = max(float(n), 1e-9)
    return float(E) * float(d) ** 4 / (64.0 * float(D) * n)


def leaf_rate(E, b, t, L) -> float:
    """Ankastre şerit (yaprak yay) uç direngenliği, N/m: k = 3 E I / L^3, I = b t^3 / 12."""
    I = float(b) * float(t) ** 3 / 12.0
    return 3.0 * float(E) * I / max(float(L), 1e-12) ** 3


# ---------------------------------------------------------------------------
# Küçük yardımcılar
# ---------------------------------------------------------------------------
def _unit(v):
    v = np.asarray(v, float)
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-15 else None


def _perp_pair(a):
    a = np.asarray(a, float)
    ref = np.array([1.0, 0.0, 0.0]) if abs(a[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(a, ref)
    u /= np.linalg.norm(u)
    return u, np.cross(a, u)


def _fmt(x, nd=1) -> str:
    return f"{x:.{nd}f}".replace(".", ",")


def _circle_fit(x, y):
    """Kasa cebirsel çember uydurma -> (cx, cy, R)."""
    A = np.column_stack([x, y, np.ones_like(x)])
    b = x * x + y * y
    AtA = A.T @ A
    try:
        sol = np.linalg.solve(AtA, A.T @ b)
    except np.linalg.LinAlgError:
        sol = np.linalg.lstsq(A, b, rcond=None)[0]
    cx, cy = sol[0] / 2.0, sol[1] / 2.0
    R2 = sol[2] + cx * cx + cy * cy
    return cx, cy, math.sqrt(max(R2, 0.0))


def _robust_circle(x, y, iters=2):
    keep = np.ones(len(x), bool)
    cx = cy = R = 0.0
    for _ in range(iters + 1):
        if keep.sum() < 3:
            break
        cx, cy, R = _circle_fit(x[keep], y[keep])
        r = np.hypot(x - cx, y - cy)
        res = np.abs(r - R)
        mad = np.median(res[keep]) + 1e-15
        new = res < max(4.0 * mad, 0.05 * R)
        if new.sum() < 3 or np.array_equal(new, keep):
            break
        keep = new
    return cx, cy, R, keep


def _ransac_circle(x, y, n_iter=256, seed=0):
    """Aykırı noktalara (ör. yay bacakları) dayanıklı çember: üçlü örneklerden en çok
    iç noktayı toplayan çember, sonra iç noktalarla Kasa. -> (cx, cy, R, inlier_mask)."""
    n = len(x)
    if n < 6:
        cx, cy, R = _circle_fit(x, y)
        return cx, cy, R, np.ones(n, bool)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_iter, 3))
    ax, ay = x[idx[:, 0]], y[idx[:, 0]]
    bx, by = x[idx[:, 1]], y[idx[:, 1]]
    qx, qy = x[idx[:, 2]], y[idx[:, 2]]
    d = 2 * (ax * (by - qy) + bx * (qy - ay) + qx * (ay - by))
    ext = max(float(np.ptp(x)), float(np.ptp(y)), 1e-300)
    ok = np.abs(d) > 1e-12 * ext * ext
    dd = np.where(ok, d, 1.0)
    a2, b2, c2 = ax * ax + ay * ay, bx * bx + by * by, qx * qx + qy * qy
    ux = np.where(ok, (a2 * (by - qy) + b2 * (qy - ay) + c2 * (ay - by)) / dd, 0)
    uy = np.where(ok, (a2 * (qx - bx) + b2 * (ax - qx) + c2 * (bx - ax)) / dd, 0)
    R = np.hypot(ax - ux, ay - uy)
    ok &= (R > 1e-6 * ext) & (R <= ext)
    if not ok.any():
        cx, cy, Rr = _circle_fit(x, y)
        return cx, cy, Rr, np.ones(n, bool)
    ux, uy, R = ux[ok], uy[ok], R[ok]
    dist = np.abs(np.hypot(x[None, :] - ux[:, None], y[None, :] - uy[:, None]) - R[:, None])
    tol = 0.01 * R[:, None] + 0.004 * ext
    cnt = (dist < tol).sum(1)
    k = int(np.argmax(cnt))
    inl = dist[k] < 3 * tol[k, 0]
    if inl.sum() < 3:
        return float(ux[k]), float(uy[k]), float(R[k]), inl
    cx, cy, Rr = _circle_fit(x[inl], y[inl])
    inl = np.abs(np.hypot(x - cx, y - cy) - Rr) < 0.03 * Rr + 0.004 * ext
    if inl.sum() >= 3:
        cx, cy, Rr = _circle_fit(x[inl], y[inl])
    return cx, cy, Rr, inl


def resample(pts, seg_len) -> np.ndarray:
    """Çoklu çizgiyi eşit yay uzunluklu parçalara böler; uçlar korunur."""
    P = np.asarray(pts, float).reshape(-1, 3)
    if len(P) < 2:
        return P.copy()
    d = np.linalg.norm(np.diff(P, axis=0), axis=1)
    keep = np.r_[True, d > 1e-15]
    P = P[keep]
    if len(P) < 2:
        return P[:1].copy()
    s = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    L = s[-1]
    n = max(1, int(math.ceil(L / max(float(seg_len), 1e-15) - 1e-9)))
    t = np.linspace(0.0, L, n + 1)
    out = np.column_stack([np.interp(t, s, P[:, k]) for k in range(3)])
    out[0] = P[0]
    out[-1] = P[-1]
    return out


def polyline_length(pts) -> float:
    P = np.asarray(pts, float).reshape(-1, 3)
    return float(np.linalg.norm(np.diff(P, axis=0), axis=1).sum()) if len(P) > 1 else 0.0


# ---------------------------------------------------------------------------
# Helis ekseni ve her-kare ölçüleri
# ---------------------------------------------------------------------------
def _turn_mean_axis(P, a0):
    """Tam tur pencere ortalamaları eksen üzerindedir (adım değişse de). -> (nokta, yön) | None."""
    c0 = P.mean(axis=0)
    ref = np.array([1.0, 0.0, 0.0]) if abs(a0[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(a0, ref)
    u /= np.linalg.norm(u)
    v = np.cross(a0, u)
    X = P - c0
    x, y = X @ u, X @ v
    cx, cy, _, _ = _ransac_circle(x, y)
    th = np.unwrap(np.arctan2(y - cy, x - cx))
    if th[-1] < th[0]:
        th = -th
    if th[-1] - th[0] < 1.2 * TWO_PI or np.any(np.diff(th) < -0.5):
        return None
    th = np.maximum.accumulate(th)
    cs = np.vstack([np.zeros((1, 3)), np.cumsum(P, axis=0)])
    lo = np.searchsorted(th, th - np.pi, side="left")
    hi = np.searchsorted(th, th + np.pi, side="right")
    ok = (th - np.pi >= th[0]) & (th + np.pi <= th[-1]) & (hi - lo >= 4)
    if ok.sum() < 3:
        return None
    cnt = (hi - lo)[ok][:, None]
    M = (cs[hi[ok]] - cs[lo[ok]]) / cnt
    cm = np.median(M, axis=0)
    dev = np.linalg.norm(M - cm, axis=1)
    lim = np.median(dev) * 3 + 1e-300
    if len(M) > 6:
        Mk = M[dev <= max(lim, np.percentile(dev, 60))]
        if len(Mk) >= 3:
            M = Mk
    cm = M.mean(axis=0)
    Y = M - cm
    w, E = np.linalg.eigh(Y.T @ Y)
    a = E[:, 2]
    if w[2] <= 1e-30:
        return None
    if float(a @ a0) < 0:
        a = -a
    return cm, a


def helix_axis(pts):
    """(Deforme) helis çoklu çizgisinin ekseni -> (nokta, birim yön).

    Önce birim teğet farklarının (eğrilik vektörleri, helis için eksene dik) ölçek matrisinin
    en küçük özvektörü; sonra tam tur pencere ortalamalarından (değişken adımda da eksen
    üzerinde kalır) doğru uydurularak iki kez iyileştirilir. Nokta: eksene dik düzleme
    izdüşümlere sağlam çember uydurmanın merkezi (ağırlık merkezine en yakın eksen noktası).
    Yön, ilk noktadan son noktaya doğru çevrilir.
    """
    P = np.asarray(pts, float).reshape(-1, 3)
    c0 = P.mean(axis=0)
    if len(P) < 5:
        if len(P) >= 2 and np.linalg.norm(P[-1] - P[0]) > 0:
            return c0, _unit(P[-1] - P[0])
        return c0, np.array([0.0, 0.0, 1.0])
    t = np.diff(P, axis=0)
    ln = np.linalg.norm(t, axis=1)
    t = t[ln > 1e-15] / ln[ln > 1e-15, None]
    k = np.diff(t, axis=0)
    M = k.T @ k
    w, E = np.linalg.eigh(M)
    if w[2] < 1e-12:      # düz çizgi
        X = P - c0
        _, Vv = np.linalg.eigh(X.T @ X)
        a = Vv[:, 2]
    else:
        a = E[:, 0]
        for _ in range(2):
            run = _coil_run(P, a)
            r = _turn_mean_axis(P[run], a) if run.sum() >= 8 else None
            if r is None:
                break
            a = r[1]
    if float(a @ (P[-1] - P[0])) < 0:
        a = -a
    run = _coil_run(P, a)
    Q = P[run] if run.sum() >= 5 else P
    u, v = _perp_pair(a)
    X = Q - c0
    cx, cy, _, _ = _ransac_circle(X @ u, X @ v)
    return c0 + cx * u + cy * v, a


def _coil_run(P, a, tol=0.2):
    """Eksen etrafında sabit yarıçaplı en uzun ardışık nokta dizisi (bacakları dışlar)."""
    u, v = _perp_pair(a)
    X = P - P.mean(axis=0)
    x, y = X @ u, X @ v
    cx, cy, R, _ = _ransac_circle(x, y)
    on = np.abs(np.hypot(x - cx, y - cy) - R) < tol * max(R, 1e-300)
    best = (0, 0)
    start = None
    for i, o in enumerate(np.r_[on, False]):
        if o and start is None:
            start = i
        elif not o and start is not None:
            if i - start > best[1] - best[0]:
                best = (start, i)
            start = None
    mask = np.zeros(len(P), bool)
    mask[best[0]:best[1]] = True
    return mask


def _fast_turn_axis(P, a):
    """coil_metrics için hızlı eksen iyileştirme: ilk ve son tam tur ortalamalarını birleştiren yön."""
    ref = np.array([1.0, 0.0, 0.0]) if abs(a[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(a, ref)
    u /= np.linalg.norm(u)
    v = np.cross(a, u)
    x = P @ u
    y = P @ v
    x = x - x.mean()
    y = y - y.mean()
    Sxx, Syy, Sxy = x @ x, y @ y, x @ y
    b = x * x + y * y
    det = Sxx * Syy - Sxy * Sxy
    if abs(det) < 1e-300:
        return a
    cx = 0.5 * (Syy * (x @ b) - Sxy * (y @ b)) / det
    cy = 0.5 * (Sxx * (y @ b) - Sxy * (x @ b)) / det
    th = np.arctan2(y - cy, x - cx)
    d = np.diff(th)
    d -= TWO_PI * np.rint(d / TWO_PI)
    total = abs(float(d.sum()))
    n = len(P)
    if total < 1.2 * TWO_PI:
        return a
    w = int(round((n - 1) * TWO_PI / total))
    if w < 4 or w >= n - 1:
        return a
    cs = np.cumsum(P, axis=0)
    m0 = cs[w - 1] / w
    m1 = (cs[-1] - cs[-w - 1]) / w
    dv = m1 - m0
    ln = float(np.sqrt(dv @ dv))
    if ln < 1e-300:
        return a
    dv /= ln
    return dv if float(dv @ a) >= 0 else -dv


def coil_metrics(pts_world, wire_d, axis_hint=None) -> dict:
    """Deforme helezon tel ekseninden ölçüler (her karede çağrılır; vektörel).

    length  : eksen boyunca uçtan uca boy (merkez çizgi uzanımı + tel çapı)
    mean_d  : ortalama sarım çapı (2 x ortalama yarıçap; Kasa çember uydurma)
    inner_d : 2 x (yarıçapların %10'luk dilimi) - tel çapı
    outer_d : 2 x (yarıçapların %90'lık dilimi) + tel çapı
    axis    : kullanılan eksen (bir sonraki karede ``axis_hint`` olarak verilebilir)

    Eksen: ipucu yoksa eğrilik vektörlerinden; her durumda ilk/son tam tur ortalamaları
    ile bir kez iyileştirilir (değişken adımlı/kapalı uçlu yaylarda eğimi düzeltir).
    """
    P = np.asarray(pts_world, float)
    wire_d = float(wire_d)
    if axis_hint is not None:
        a = np.asarray(axis_hint, float)
        a = a / np.linalg.norm(a)
    else:
        t = P[1:] - P[:-1]
        t /= np.maximum(np.sqrt(np.einsum("ij,ij->i", t, t)), 1e-300)[:, None]
        k = t[1:] - t[:-1]
        _, E = np.linalg.eigh(k.T @ k)
        a = E[:, 0]
    if len(P) >= 8:
        a = _fast_turn_axis(P, a)
    h = P @ a
    length = float(h.max() - h.min()) + wire_d
    ref = np.array([1.0, 0.0, 0.0]) if abs(a[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(a, ref)
    u /= np.linalg.norm(u)
    v = np.cross(a, u)
    x = P @ u
    y = P @ v
    x = x - x.mean()
    y = y - y.mean()
    Sxx, Syy, Sxy = x @ x, y @ y, x @ y
    b = x * x + y * y
    det = Sxx * Syy - Sxy * Sxy
    if abs(det) > 1e-300:
        cx = 0.5 * (Syy * (x @ b) - Sxy * (y @ b)) / det
        cy = 0.5 * (Sxx * (y @ b) - Sxy * (x @ b)) / det
    else:
        cx = cy = 0.0
    r = np.hypot(x - cx, y - cy)
    n = len(r)
    i10, i90 = n // 10, (9 * n) // 10
    rs = np.partition(r, (i10, i90))
    return {"length": length, "mean_d": 2.0 * float(r.mean()),
            "inner_d": max(0.0, 2.0 * float(rs[i10]) - wire_d),
            "outer_d": 2.0 * float(rs[i90]) + wire_d, "axis": a}


# ---------------------------------------------------------------------------
# Üreteçler (örnek model ve testler)
# ---------------------------------------------------------------------------
def coil_centerline(mean_d, wire_d, turns, free_length=None, pitch=None, closed_ends=False,
                    n_per_turn=36, handedness="right", start_angle=0.0) -> np.ndarray:
    """+Z boyunca helezon yay merkez çizgisi (alt tel merkezi z = wire_d/2).

    closed_ends=True: uçlarda ~1 ölü sarım (adım = tel çapı), ortada adım ``free_length``'e
    göre çözülür. Aksi halde sabit adım (``pitch`` ya da ``free_length``'ten).
    """
    R = mean_d / 2.0
    n = float(turns)
    N = max(8, int(math.ceil(n * n_per_turn)))
    t = np.linspace(0.0, n, N + 1)
    if closed_ends:
        t1, tw = min(0.75, n / 4), min(0.5, n / 4)
        def blend(tt):
            s1 = np.clip((tt - t1) / tw, 0, 1)
            s2 = np.clip((n - t1 - tt) / tw, 0, 1)
            s = np.minimum(s1, s2)
            return 0.5 - 0.5 * np.cos(np.pi * s)
        tt = np.linspace(0.0, n, 20 * N + 1)
        bl = blend(tt)
        A_mid = np.trapezoid(bl, tt)
        A_end = n - A_mid
        H = (free_length - wire_d) if free_length is not None else (pitch or 2 * wire_d) * n
        p_end = wire_d
        p_mid = (H - p_end * A_end) / max(A_mid, 1e-12)
        p = p_end + (p_mid - p_end) * bl
        hz = np.concatenate([[0.0], np.cumsum(0.5 * (p[1:] + p[:-1]) * np.diff(tt))])
        z = np.interp(t, tt, hz)
    else:
        if pitch is None:
            pitch = ((free_length - wire_d) / n) if free_length is not None else 2 * wire_d
        z = pitch * t
    sgn = 1.0 if handedness == "right" else -1.0
    ang = start_angle + sgn * TWO_PI * t
    return np.column_stack([R * np.cos(ang), R * np.sin(ang), z + wire_d / 2.0])


def torsion_centerline(mean_d, wire_d, turns, leg1, leg2, pitch=None, n_per_turn=36,
                       leg_step=None) -> np.ndarray:
    """Burulma yayı: +Z ekseninde helis + iki uçta teğet düz bacak (uzunluklar leg1, leg2)."""
    pitch = pitch if pitch is not None else wire_d * 1.1
    coil = coil_centerline(mean_d, wire_d, turns, pitch=pitch, n_per_turn=n_per_turn)
    step = leg_step or (math.pi * mean_d / n_per_turn)
    a0, a1 = 0.0, TWO_PI * float(turns)
    t0 = np.array([-math.sin(a0), math.cos(a0), 0.0])     # yatay teğetler
    t1 = np.array([-math.sin(a1), math.cos(a1), 0.0])
    n1 = max(2, int(math.ceil(leg1 / step)))
    n2 = max(2, int(math.ceil(leg2 / step)))
    l1 = coil[0] - np.outer(np.linspace(leg1, 0, n1 + 1)[:-1], t0)
    l2 = coil[-1] + np.outer(np.linspace(0, leg2, n2 + 1)[1:], t1)
    return np.vstack([l1, coil, l2])


def _rmf(P):
    """Dönmesi en az (paralel taşıma) çerçeveleri: (T, N1, N2)."""
    T = np.gradient(P, axis=0)
    T /= np.maximum(np.linalg.norm(T, axis=1, keepdims=True), 1e-300)
    N1 = np.zeros_like(P)
    u, _ = _perp_pair(T[0])
    N1[0] = u
    for i in range(1, len(P)):
        n = N1[i - 1] - T[i] * float(N1[i - 1] @ T[i])
        ln = np.linalg.norm(n)
        if ln < 1e-12:
            n, _ = _perp_pair(T[i])
            ln = 1.0
        N1[i] = n / ln
    N2 = np.cross(T, N1)
    return T, N1, N2


def tube_mesh(pts, radius, n_sides=12, caps=True):
    """Merkez çizgisi boyunca dairesel kesitli tüp ağı -> (V, F), dışa dönük normaller."""
    P = np.asarray(pts, float)
    T, N1, N2 = _rmf(P)
    ang = np.linspace(0, TWO_PI, n_sides, endpoint=False)
    ca, sa = np.cos(ang), np.sin(ang)
    V = (P[:, None, :] + radius * (ca[None, :, None] * N1[:, None, :] + sa[None, :, None] * N2[:, None, :]))
    V = V.reshape(-1, 3)
    n = len(P)
    i = np.arange(n - 1)[:, None]
    j = np.arange(n_sides)[None, :]
    a = i * n_sides + j
    b = i * n_sides + (j + 1) % n_sides
    c = (i + 1) * n_sides + (j + 1) % n_sides
    d = (i + 1) * n_sides + j
    F = np.concatenate([np.stack([a, b, c], -1).reshape(-1, 3), np.stack([a, c, d], -1).reshape(-1, 3)])
    if caps:
        c0 = len(V)
        c1 = c0 + 1
        V = np.vstack([V, P[0], P[-1]])
        jj = np.arange(n_sides)
        f0 = np.column_stack([np.full(n_sides, c0), (jj + 1) % n_sides, jj])
        last = (n - 1) * n_sides
        f1 = np.column_stack([np.full(n_sides, c1), last + jj, last + (jj + 1) % n_sides])
        F = np.vstack([F, f0, f1])
    # yön denetimi: hacim negatifse çevir
    tri = V[F]
    vol = np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6.0
    if vol < 0:
        F = F[:, ::-1]
    return V, F.astype(np.int64)


def strip_mesh(pts, width, thickness, width_dir):
    """Düzlemsel bir orta çizgi boyunca dikdörtgen kesitli şerit ağı -> (V, F)."""
    P = np.asarray(pts, float)
    w = _unit(width_dir)
    T = np.gradient(P, axis=0)
    T /= np.linalg.norm(T, axis=1, keepdims=True)
    Nn = np.cross(w, T)
    Nn /= np.linalg.norm(Nn, axis=1, keepdims=True)
    hb, ht = width / 2.0, thickness / 2.0
    corners = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
    V = np.stack([P + sw * hb * w + sn * ht * Nn for sw, sn in corners], axis=1).reshape(-1, 3)
    n = len(P)
    F = []
    for k in range(4):
        k2 = (k + 1) % 4
        for i in range(n - 1):
            a, b = i * 4 + k, i * 4 + k2
            c, d = (i + 1) * 4 + k2, (i + 1) * 4 + k
            F += [[a, b, c], [a, c, d]]
    F += [[0, 2, 1], [0, 3, 2]]
    l = (n - 1) * 4
    F += [[l, l + 1, l + 2], [l, l + 2, l + 3]]
    F = np.array(F, np.int64)
    tri = V[F]
    vol = np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6.0
    if vol < 0:
        F = F[:, ::-1]
    return V, F


# ---------------------------------------------------------------------------
# Ağ yardımcıları
# ---------------------------------------------------------------------------
def _edges(F, n):
    E = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    E = np.sort(E, axis=1)
    key = E[:, 0].astype(np.int64) * n + E[:, 1]
    key = np.unique(key)
    return np.column_stack([key // n, key % n])


def _components(n, E):
    """Vektörel birleşim-bul (min etiket asma + işaretçi atlama) -> kök etiketleri."""
    parent = np.arange(n)
    if len(E) == 0:
        return parent
    i, j = E[:, 0], E[:, 1]
    for _ in range(200):
        pi, pj = parent[i], parent[j]
        if np.array_equal(pi, pj):
            break
        lo = np.minimum(pi, pj)
        hi = np.maximum(pi, pj)
        np.minimum.at(parent, hi, lo)
        for _ in range(64):
            pp = parent[parent]
            if np.array_equal(pp, parent):
                break
            parent = pp
    return parent


def _sample_surface(V, F, n, seed=0):
    tri = V[F]
    area = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    tot = area.sum()
    if tot <= 0:
        return V.copy()
    rng = np.random.default_rng(seed)
    idx = rng.choice(len(F), size=n, p=area / tot)
    r1 = np.sqrt(rng.random(n))
    r2 = rng.random(n)
    t = tri[idx]
    return (1 - r1)[:, None] * t[:, 0] + (r1 * (1 - r2))[:, None] * t[:, 1] + (r1 * r2)[:, None] * t[:, 2]


# ---------------------------------------------------------------------------
# Helezon tanıma
# ---------------------------------------------------------------------------
def _unwrap(V, F, c, a):
    """Ağ kenarları boyunca sarılmamış açı. -> dict ya da None."""
    u, v = _perp_pair(a)
    X = V - c
    h = X @ a
    x, y = X @ u, X @ v
    r = np.hypot(x, y)
    th = np.arctan2(y, x)
    Rm = float(np.median(r))
    if Rm <= 0:
        return None
    valid = r > 0.25 * Rm
    E = _edges(F, len(V))
    E = E[valid[E[:, 0]] & valid[E[:, 1]]]
    if len(E) < 10:
        return None
    ti, tj = th[E[:, 0]], th[E[:, 1]]
    dth = (tj - ti + np.pi) % TWO_PI - np.pi
    jump = np.rint((ti + dth - tj) / TWO_PI).astype(np.int64)
    lab = _components(len(V), E[jump == 0])
    JE = E[jump != 0]
    jj = jump[jump != 0]
    segs, counts = np.unique(lab[valid], return_counts=True)
    adj: dict = {}
    if len(JE):
        trip = np.unique(np.column_stack([lab[JE[:, 0]], lab[JE[:, 1]], jj]), axis=0)
        for la, lb, jv in trip:
            adj.setdefault(int(la), []).append((int(lb), int(jv)))
            adj.setdefault(int(lb), []).append((int(la), -int(jv)))
    start = int(segs[np.argmax(counts)])
    kseg = {start: 0}
    conflicts = 0
    dq = deque([start])
    while dq:
        s = dq.popleft()
        for t, jv in adj.get(s, ()):
            kv = kseg[s] + jv
            if t not in kseg:
                kseg[t] = kv
                dq.append(t)
            elif kseg[t] != kv:
                conflicts += 1
    conflicts //= 2
    keys = np.fromiter(kseg.keys(), np.int64)
    vals = np.fromiter(kseg.values(), np.int64)
    kmap = np.full(len(V), np.iinfo(np.int64).min)
    kmap[keys] = vals
    kv = kmap[lab]
    used = valid & (kv != np.iinfo(np.int64).min)
    phi = th + TWO_PI * np.where(used, kv, 0)
    return {"phi": phi, "h": h, "r": r, "used": used, "conflicts": conflicts,
            "nseg": len(kseg), "u": u, "v": v}


def _bin_centerline(uw, c, a, per_turn=32, sub=4):
    """Açıya göre çekirdek yumuşatmalı merkez çizgisi -> (C (M,3), pc (M,), lo, hi).

    Sert kutu sınırları tüp halkalarını bölüp ağırlık merkezini oynatır; bu yüzden ince
    histogram (kutu/4) Gauss çekirdeğiyle (sigma = yarım kutu) yumuşatılır. Ortalama
    silindirik koordinatlarda (r, h) alınır: Kartezyen ortalamanın yay boyunca yarıçapı
    küçültme yanlılığı olmaz.
    """
    used = uw["used"]
    ph = uw["phi"][used]
    rr = uw["r"][used]
    hh = uw["h"][used]
    if len(ph) < 4:
        return None
    lo, hi = float(ph.min()), float(ph.max())
    span = hi - lo
    if span <= 0:
        return None
    wb = TWO_PI / per_turn
    nf = max(sub * 4, int(math.ceil(span / (wb / sub))))
    idx = np.minimum(((ph - lo) / span * nf).astype(np.int64), nf - 1)
    cnt = np.bincount(idx, minlength=nf).astype(float)
    sr = np.bincount(idx, rr, nf)
    sh = np.bincount(idx, hh, nf)
    sp = np.bincount(idx, ph, nf)
    sig = sub / 2.0
    kx = np.arange(-3 * int(sig) - 1, 3 * int(sig) + 2)
    ker = np.exp(-0.5 * (kx / sig) ** 2)
    cs = np.convolve(cnt, ker, "same")
    take = np.arange(sub // 2, nf, sub)
    take = take[cs[take] > 1.0]
    if len(take) < 2:
        return None
    cs = cs[take]
    r_ = np.convolve(sr, ker, "same")[take] / cs
    h_ = np.convolve(sh, ker, "same")[take] / cs
    pc = np.convolve(sp, ker, "same")[take] / cs
    u, v = uw["u"], uw["v"]
    C = (c + np.outer(r_ * np.cos(pc), u) + np.outer(r_ * np.sin(pc), v) + np.outer(h_, a))
    return C, pc, lo, hi


def _ring_quality(X, a, robust=False):
    """Eksene dik izdüşümün halka kalitesi -> (göreli std, cx, cy) | None.

    robust=True: RANSAC çember (bacaklar gibi aykırı köşelere dayanıklı); iç nokta oranı
    düşükse ceza eklenir.
    """
    u, v = _perp_pair(a)
    x, y = X @ u, X @ v
    if robust:
        cx, cy, R, inl = _ransac_circle(x, y, n_iter=96)
        if R <= 0 or inl.sum() < 10:
            return None
        r = np.hypot(x - cx, y - cy)
        rel = float(np.std(r[inl] - R) / R) + 0.25 * (1.0 - float(inl.mean()))
        xs, ys = x[inl], y[inl]
    else:
        cx, cy, R = _circle_fit(x, y)
        if R <= 0:
            return None
        r = np.hypot(x - cx, y - cy)
        rel = float(np.std(r - R) / R)
        xs, ys = x, y
    sect = np.bincount(((np.arctan2(ys - cy, xs - cx) + np.pi) / TWO_PI * 12).astype(int) % 12,
                       minlength=12)
    if (sect == 0).any():
        return None
    return rel, cx, cy


def _refine_axis(X, a, rel, robust=False):
    """Halka kalitesini en aza indiren eksen yönü (desen araması, 10° -> 0,05°)."""
    a = np.asarray(a, float)
    step = math.radians(10.0)
    while step > math.radians(0.05):
        improved = False
        u, v = _perp_pair(a)
        for d in (u, -u, v, -v):
            cand = a * math.cos(step) + d * math.sin(step)
            q = _ring_quality(X, cand, robust)
            if q is not None and q[0] < rel - 1e-12:
                a, rel, improved = cand / np.linalg.norm(cand), q[0], True
                break
        if not improved:
            step *= 0.5
    return a, rel


def fit_coil(V, F) -> dict | None:
    """Helezon tüp ağından (parça-yerel) yay geometrisi; helezon değilse None.

    Yöntem: eksen adayları (PCA + koordinat eksenleri) arasından, eksene dik düzleme
    izdüşen köşelerin çember uydurma kalitesi en iyi olan seçilir. Sonra her köşeye ağ
    kenarları boyunca açı farkları toplanarak *sarılmamış açı* verilir (dal kesimini geçen
    kenarlar kesilir, parçalar arası tam tur sıçramaları çizge üzerinde yayılır). Köşeler
    açıya göre (tur başına 32 kutu) gruplanır; kutu ağırlık merkezleri merkez çizgisidir.
    Eksen merkez çizgisinden yeniden kestirilip işlem bir kez tekrarlanır.

    Dönüş: axis_point, axis_dir, mean_d, wire_d, turns, free_length (köşelerin eksen
    boyunca uzanımı), centerline (N,3), handedness ('right'|'left'), score (0..1) ve ek
    olarak pitch, closed_ends, legs_fraction.
    """
    V = np.asarray(V, float).reshape(-1, 3)
    F = np.asarray(F, np.int64).reshape(-1, 3)
    if len(V) < 30 or len(F) < 30:
        return None
    c0 = V.mean(axis=0)
    X = V - c0
    _, ev = np.linalg.eigh(X.T @ X)
    cands = [ev[:, 0], ev[:, 1], ev[:, 2], np.eye(3)[0], np.eye(3)[1], np.eye(3)[2]]
    rng = np.random.default_rng(0)
    sub = X if len(X) <= 4000 else X[rng.choice(len(X), 4000, replace=False)]
    robust = False
    scored = []
    for a in cands:
        ev_ = _ring_quality(sub, a)
        if ev_ is not None:
            scored.append((ev_[0], a))
    if not scored or min(s_[0] for s_ in scored) > 0.12:
        # bacaklar gibi aykırı köşeler olabilir: RANSAC halka kalitesiyle yeniden dene
        robust = True
        sub = sub if len(sub) <= 600 else sub[rng.choice(len(sub), 600, replace=False)]
        scored = []
        for a in cands:
            ev_ = _ring_quality(sub, a, True)
            if ev_ is not None:
                scored.append((ev_[0], a))
    if not scored:
        return None
    scored.sort(key=lambda t: t[0])
    best = None
    tried = []
    for rel, a in scored[:3]:
        if any(abs(float(a @ b)) > 0.995 for b in tried):
            continue
        tried.append(a)
        a2, rel2 = _refine_axis(sub, a, rel, robust)
        if best is None or rel2 < best[0]:
            best = (rel2, a2)
    if best is None or best[0] > 0.3:
        return None
    a = best[1]
    q = _ring_quality(sub, a, robust)
    u, v = _perp_pair(a)
    c = c0 + q[1] * u + q[2] * v
    best = (best[0], a, c)
    _, a, c = best
    res = None
    for _ in range(3):
        uw = _unwrap(V, F, c, a)
        if uw is None or uw["used"].sum() < 20:
            return None
        cl = _bin_centerline(uw, c, a)
        if cl is None or len(cl[0]) < 6:
            return None
        res = (uw, cl)
        if (cl[3] - cl[2]) / TWO_PI < 1.0:
            break
        c_new, a_new = helix_axis(cl[0])
        if float(a_new @ a) < 0:
            a_new = -a_new
        moved = (1 - abs(float(a_new @ a)) < 1e-6 and
                 np.linalg.norm((c_new - c) - a * float((c_new - c) @ a)) < 1e-4 * np.median(uw["r"]))
        a, c = a_new, c_new
        if moved:
            uw = _unwrap(V, F, c, a)
            cl = _bin_centerline(uw, c, a) if uw is not None else None
            if cl is None:
                return None
            res = (uw, cl)
            break
    uw, (C, pc, lo, hi) = res
    if uw["conflicts"] > 0:
        uw, (C, pc, lo, hi) = _fix_by_height(V, uw, C, pc, a, c)
    turns_all = (hi - lo) / TWO_PI
    if turns_all < 1.0:
        return None
    # merkez çizgisi büyüklükleri
    Xc = C - c
    hc = Xc @ a
    rc = np.linalg.norm(Xc - np.outer(hc, a), axis=1)
    R = float(np.median(rc))
    if R <= 0:
        return None
    coil = np.abs(rc - R) < 0.15 * R
    legs_fraction = 1.0 - float(coil.mean())
    if coil.sum() < 6:
        return None
    # tel çapı: köşelerin yerel merkez çizgisine dik uzaklığı
    used = uw["used"]
    ph = uw["phi"][used]
    P = V[used]
    cl_at = np.column_stack([np.interp(ph, pc, C[:, k]) for k in range(3)])
    tang = np.gradient(C, pc, axis=0)
    tg = np.column_stack([np.interp(ph, pc, tang[:, k]) for k in range(3)])
    tg /= np.maximum(np.linalg.norm(tg, axis=1, keepdims=True), 1e-300)
    D = P - cl_at
    D -= tg * np.einsum("ij,ij->i", D, tg)[:, None]
    dp = np.linalg.norm(D, axis=1)
    inner = (ph > lo + 0.1 * TWO_PI) & (ph < hi - 0.1 * TWO_PI)
    coil_v = np.interp(ph, pc, coil.astype(float)) > 0.5
    sel = inner & coil_v
    if sel.sum() < 10:
        sel = coil_v if coil_v.sum() >= 10 else np.ones(len(dp), bool)
    rw = float(np.median(dp[sel]))
    if rw <= 0:
        return None
    wire_d = 2.0 * rw
    good = sel & (dp > 0.5 * rw)
    mad = float(np.median(np.abs(dp[good] - rw))) if good.any() else rw
    # yalnız helezon kısmı
    pcc, hcc, rcc = pc[coil], hc[coil], rc[coil]
    if coil.all():
        turns = float((hi - lo) / TWO_PI)
    else:
        turns = float((pcc.max() - pcc.min()) / TWO_PI + 1.0 / 32)
    dh = np.diff(hcc)
    sgn = 1.0 if hcc[-1] >= hcc[0] else -1.0
    mono = float(np.mean((dh * sgn > -0.05 * rw)))
    handed = "right" if sgn > 0 else "left"
    # eksen yönü: merkez çizgisi alttan üste
    centerline = C.copy()
    pc_o = pc - pc.min()
    if sgn < 0:          # sol el: ekseni çevir (merkez çizgisi yine alttan üste çıkar)
        a = -a
        hc = -hc
    h_all = (V - c) @ a
    free_length = float(h_all.max() - h_all.min())
    r_all = np.linalg.norm((V - c) - np.outer(h_all, a), axis=1)
    legs_out = float(np.mean(r_all > R + 1.5 * wire_d))      # dışa uzanan bacaklar (mandal yayı)
    hooks_in = float(np.mean(r_all < R - 1.5 * wire_d))      # eksene giren kancalar (çekme yayı)
    # adım ve kapalı uç
    hcoil = hc[coil]
    pcoil = pc_o[coil]
    slope = np.gradient(hcoil, pcoil) * TWO_PI if len(pcoil) > 2 else np.array([0.0])
    mid = (pcoil > pcoil.min() + TWO_PI) & (pcoil < pcoil.max() - TWO_PI)
    pitch_mid = float(np.median(slope[mid])) if mid.sum() >= 3 else float(np.median(slope))
    e1 = pcoil < pcoil.min() + 0.5 * TWO_PI
    e2 = pcoil > pcoil.max() - 0.5 * TWO_PI
    p_e1 = float(np.mean(slope[e1])) if e1.any() else pitch_mid
    p_e2 = float(np.mean(slope[e2])) if e2.any() else pitch_mid
    closed = bool(turns >= 3.0 and pitch_mid > 1.3 * wire_d and
                  max(p_e1, p_e2) < 0.6 * pitch_mid and max(p_e1, p_e2) < 1.6 * wire_d)
    # puan
    s_circle = 1.0 - min(1.0, float(np.std(rcc)) / R / 0.1)
    s_tube = 1.0 - min(1.0, mad / rw / 0.25)
    s_turns = min(1.0, max(0.0, (turns - 0.8) / 0.7))
    ratio = wire_d / (2 * R)
    s_ratio = 1.0 if 0.02 <= ratio <= 0.6 else 0.0
    s_conn = 1.0 - min(1.0, uw["conflicts"] / max(1, uw["nseg"]))
    score = s_circle * s_tube * s_turns * min(1.0, mono) * s_ratio * s_conn * (1 - 0.5 * legs_fraction)
    score *= 1.0 - 0.5 * min(1.0, float(np.mean(np.abs(np.linalg.norm(
        (V - c) - np.outer((V - c) @ a, a), axis=1) - R) > 1.5 * wire_d)))
    if s_ratio == 0 or turns < 1.0 or score < 0.2:
        return None
    hp = c + a * float(np.min(h_all))
    return {
        "axis_point": hp, "axis_dir": a, "mean_d": 2.0 * R, "wire_d": wire_d,
        "turns": turns, "free_length": free_length, "centerline": centerline,
        "handedness": handed, "score": float(score), "pitch": pitch_mid,
        "closed_ends": closed, "legs_fraction": legs_out, "hooks_fraction": hooks_in,
        "off_coil_fraction": legs_fraction,
    }


def _fix_by_height(V, uw, C, pc, a, c):
    """Tur sıçrama çelişkilerinde: her köşenin turunu merkez çizgisi yüksekliğine göre seç."""
    th = (uw["phi"]) % TWO_PI
    h = uw["h"]
    used = uw["used"].copy()
    hc = (C - c) @ a
    order = np.argsort(pc)
    pcs, hcs = pc[order], hc[order]
    for _ in range(2):
        kmin = int(math.floor((pcs.min() - np.pi) / TWO_PI)) - 1
        kmax = int(math.ceil((pcs.max() + np.pi) / TWO_PI)) + 1
        best = np.full(len(V), np.inf)
        phi = uw["phi"].copy()
        for k in range(kmin, kmax + 1):
            cand = th + TWO_PI * k
            inr = (cand >= pcs.min() - 0.2) & (cand <= pcs.max() + 0.2)
            err = np.where(inr, np.abs(h - np.interp(cand, pcs, hcs)), np.inf)
            better = err < best
            best = np.where(better, err, best)
            phi = np.where(better, cand, phi)
        used = uw["used"] & np.isfinite(best)
        uw = dict(uw, phi=phi, used=used)
        cl = _bin_centerline(uw, c, a)
        C, pc = cl[0], cl[1]
        hc = (C - c) @ a
        order = np.argsort(pc)
        pcs, hcs = pc[order], hc[order]
    uw["conflicts"] = 0
    return uw, cl


# ---------------------------------------------------------------------------
# Şerit (yaprak yay) tanıma
# ---------------------------------------------------------------------------
def fit_strip(V, F, thickness=None) -> dict | None:
    """İnce şerit/yaprak yay: orta çizgi (yerel), genişlik, kalınlık; şerit değilse None.

    Genişlik yönü: alan ağırlıklı yüzey normallerinin ölçek matrisinin en küçük özvektörü
    (bükülmüş şeritte normaller genişliğe dik bir düzlemi tarar); düz şeritte düzlem içi
    küçük PCA ekseni. Yüzeyden örneklenen noktalar genişliğe dik düzleme izdüşürülür; ızgara
    üzerinde çift-tarama BFS en uzun yolu (orta çizgi) verir, yerel ortalamayla ortalanır.
    """
    V = np.asarray(V, float).reshape(-1, 3)
    F = np.asarray(F, np.int64).reshape(-1, 3)
    if len(F) < 8:
        return None
    tri = V[F]
    cr = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    a2 = np.linalg.norm(cr, axis=1)
    ok = a2 > 0
    if not ok.any():
        return None
    nrm = cr[ok] / a2[ok, None]
    area = 0.5 * a2[ok]
    A = float(area.sum())
    vol = abs(float(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum()) / 6.0)
    M = (nrm * area[:, None]).T @ nrm
    w, E = np.linalg.eigh(M)
    c0 = V.mean(0)
    if w[1] < 0.15 * w[2]:
        n = E[:, 2]
        X = V - c0
        Pin = X - np.outer(X @ n, n)
        _, E2 = np.linalg.eigh(Pin.T @ Pin)
        wd = E2[:, 1] - n * float(E2[:, 1] @ n)
        wd = _unit(wd)
    else:
        wd = E[:, 0]
    if wd is None:
        return None
    sw = V @ wd
    b = float(sw.max() - sw.min())
    S = _sample_surface(V, F, 4000)
    e1, e2 = _perp_pair(wd)
    P2 = np.column_stack([S @ e1, S @ e2])
    ext = float(np.ptp(P2, axis=0).max())
    if ext <= 0 or b <= 0:
        return None
    t0 = thickness if thickness else (2 * vol / A if vol > 0 else None)
    h = max(ext / 250.0, 0.6 * t0) if t0 else ext / 150.0
    path = _grid_longest_path(P2, h)
    if path is None or len(path) < 3:
        return None
    # yerel ortalama ile ortala, yumuşat
    rad = max(1.5 * h, (t0 or h) * 1.2)
    mid = []
    for q in path:
        d2 = np.sum((P2 - q) ** 2, axis=1)
        near = d2 < rad * rad
        mid.append(P2[near].mean(0) if near.any() else q)
    mid = np.array(mid)
    if len(mid) >= 5:
        k = np.ones(5) / 5
        sm = np.column_stack([np.convolve(np.pad(mid[:, i], 2, mode="edge"), k, "valid") for i in range(2)])
        sm[0], sm[-1] = mid[0], mid[-1]
        mid = sm
    # uçları bant sonuna uzat
    for end, nb in ((0, 1), (-1, -2)):
        d = mid[end] - mid[nb]
        dn = np.linalg.norm(d)
        if dn > 0:
            d /= dn
            proj = (P2 - mid[end]) @ d
            lat = np.linalg.norm((P2 - mid[end]) - np.outer(proj, d), axis=1)
            sel = lat < rad
            if sel.any() and proj[sel].max() > 0:
                mid[end] = mid[end] + d * float(proj[sel].max())
    m3 = np.column_stack([mid, np.zeros(len(mid))])
    L = polyline_length(m3)
    if L <= 0:
        return None
    # bant kalınlığı: örneklerin orta çizgiye uzaklığı
    dist = _dist_to_polyline_2d(P2, mid)
    t_band = 2.0 * float(np.median(dist))
    if thickness:
        t = float(thickness)
    elif vol > 0 and t_band > 0 and 0.5 < (vol / (b * L)) / t_band < 2.0:
        t = vol / (b * L)
    else:
        t = t_band
    if t <= 0:
        return None
    p95 = float(np.percentile(dist, 95))
    if t > 0.35 * b or t > 0.12 * L or p95 > 0.75 * t + h:
        return None
    wmid = 0.5 * (sw.max() + sw.min())
    midline = np.outer(mid[:, 0], e1) + np.outer(mid[:, 1], e2) + wmid * wd
    seg = L / max(10, min(200, int(L / max(t, 1e-9))))
    midline = resample(midline, seg)
    score = float(max(0.0, 1.0 - p95 / (0.75 * t + h)) * 0.5 + 0.5)
    return {"midline": midline, "width": b, "thickness": t, "length": L, "width_dir": wd,
            "score": score}


def _grid_longest_path(P2, h):
    lo = P2.min(0)
    ij = np.floor((P2 - lo) / h).astype(np.int64)
    cells = {tuple(x) for x in np.unique(ij, axis=0).tolist()}
    if len(cells) < 3:
        return None
    nbrs = [(di, dj) for di in (-1, 0, 1) for dj in (-1, 0, 1) if di or dj]

    def bfs(start, cellset):
        dist = {start: 0}
        par = {start: None}
        dq = deque([start])
        last = start
        while dq:
            c = dq.popleft()
            last = c
            for di, dj in nbrs:
                nb = (c[0] + di, c[1] + dj)
                if nb in cellset and nb not in dist:
                    dist[nb] = dist[c] + 1
                    par[nb] = c
                    dq.append(nb)
        far = max(dist, key=dist.get)
        return far, par, dist

    start = next(iter(cells))
    _, _, d0 = bfs(start, cells)
    if len(d0) < 0.9 * len(cells):          # bağlantısız: bir kez genişlet
        cells = cells | {(c[0] + di, c[1] + dj) for c in cells for di, dj in nbrs}
        _, _, d0 = bfs(start, cells)
    a, _, _ = bfs(start, cells)
    b, par, _ = bfs(a, cells)
    path = []
    c = b
    while c is not None:
        path.append(c)
        c = par[c]
    return (np.array(path, float) + 0.5) * h + lo


def _dist_to_polyline_2d(P, Q):
    A = Q[:-1]
    B = Q[1:]
    AB = B - A
    L2 = np.maximum(np.einsum("ij,ij->i", AB, AB), 1e-300)
    best = np.full(len(P), np.inf)
    for s in range(0, len(A), 64):
        a, ab, l2 = A[s:s + 64], AB[s:s + 64], L2[s:s + 64]
        t = np.clip(((P[:, None, :] - a[None]) * ab[None]).sum(-1) / l2[None], 0, 1)
        d = np.linalg.norm(P[:, None, :] - (a[None] + t[..., None] * ab[None]), axis=-1)
        best = np.minimum(best, d.min(1))
    return best


# ---------------------------------------------------------------------------
# SOLIDWORKS ipuçları
# ---------------------------------------------------------------------------
def _f(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _chain(paths, tol):
    """Uç uca değen yolları tek çoklu çizgide birleştirir (en uzundan başlayarak)."""
    paths = [p for p in paths if len(p) >= 2]
    if not paths:
        return None
    paths.sort(key=polyline_length, reverse=True)
    cur = paths.pop(0)
    changed = True
    while changed and paths:
        changed = False
        for i, p in enumerate(paths):
            if np.linalg.norm(p[0] - cur[-1]) < tol:
                cur = np.vstack([cur, p[1:]])
            elif np.linalg.norm(p[-1] - cur[-1]) < tol:
                cur = np.vstack([cur, p[::-1][1:]])
            elif np.linalg.norm(p[-1] - cur[0]) < tol:
                cur = np.vstack([p[:-1], cur])
            elif np.linalg.norm(p[0] - cur[0]) < tol:
                cur = np.vstack([p[::-1][:-1], cur])
            else:
                continue
            paths.pop(i)
            changed = True
            break
    return cur


def sweep_info(hints: dict) -> dict | None:
    """Süpürme ipucunu çözer -> {points (N,3), shape, diameter | width+height, n_paths}."""
    if not isinstance(hints, dict):
        return None
    sps = hints.get("sweep_paths") or []
    if not isinstance(sps, list):
        return None
    paths, profs = [], []
    for sp in sps:
        if not isinstance(sp, dict):
            continue
        try:
            P = np.asarray(sp.get("points"), float).reshape(-1, 3)
        except (TypeError, ValueError):
            continue
        P = P[np.isfinite(P).all(1)]
        if len(P) < 2:
            continue
        paths.append(P)
        profs.append(sp.get("profile") if isinstance(sp.get("profile"), dict) else {})
    if not paths:
        return None
    prof = next((p for p in profs if p.get("shape")), profs[0])
    shape = str(prof.get("shape", "circle")).lower()
    d = _f(prof.get("diameter"))
    w = _f(prof.get("width"))
    hgt = _f(prof.get("height"))
    size = d or max(w or 0, hgt or 0) or 1e-3
    P = _chain(paths, tol=max(1e-6, 0.5 * size))
    out = {"points": P, "shape": "rect" if shape.startswith("rect") else "circle",
           "n_paths": len(paths)}
    if out["shape"] == "circle":
        if d is None:
            return None
        out["diameter"] = d
    else:
        if w is None or hgt is None:
            return None
        out["width"], out["height"] = w, hgt
    return out


def centerline_from_hints(hints: dict) -> tuple[np.ndarray, float] | None:
    """Süpürme yolu (parça-yerel, birleştirilmiş) + tel çapı (yalnız daire profil).

    Dikdörtgen profil için ``sweep_info`` kullanın (genişlik/yükseklik verir).
    """
    info = sweep_info(hints)
    if info is None or info["shape"] != "circle":
        return None
    return info["points"], float(info["diameter"])


def helix_points(diameter, pitch, turns, axis_point=(0, 0, 0), axis_dir=(0, 0, 1),
                 n_per_turn=36, start_dir=None) -> np.ndarray:
    """Helis ipucundan merkez çizgisi (başlangıç açısı bilinmiyorsa start_dir'den)."""
    a = _unit(np.asarray(axis_dir, float))
    u, v = _perp_pair(a)
    if start_dir is not None:
        s = np.asarray(start_dir, float)
        s = s - a * float(s @ a)
        if np.linalg.norm(s) > 0:
            u = _unit(s)
            v = np.cross(a, u)
    N = max(8, int(math.ceil(turns * n_per_turn)))
    t = np.linspace(0, turns, N + 1)
    ang = TWO_PI * t
    R = diameter / 2
    return (np.asarray(axis_point, float) + np.outer(R * np.cos(ang), u) +
            np.outer(R * np.sin(ang), v) + np.outer(pitch * t, a))


def wire_path_info(pts, wire_d) -> dict:
    """Tel yolunu çözümler: helezon kısmı, bacaklar, adım, kapalı uç.

    Dönüş: is_helix (saf helezon), has_coil (en az 1 tur helezon kısmı), turns, mean_d,
    helix_fraction (yol uzunluğu oranı), axis_point, axis_dir, free_length, pitch,
    closed_ends, handedness, length.
    """
    P0 = np.asarray(pts, float).reshape(-1, 3)
    Ltot = polyline_length(P0)
    out = {"is_helix": False, "has_coil": False, "turns": 0.0, "mean_d": None,
           "helix_fraction": 0.0, "axis_point": None, "axis_dir": None, "free_length": None,
           "pitch": None, "closed_ends": False, "handedness": None, "length": Ltot}
    if len(P0) < 4 or Ltot <= 0:
        return out
    P = resample(P0, Ltot / min(800, max(50, len(P0) * 2)))
    c, a = helix_axis(P)
    X = P - c
    h = X @ a
    rv = X - np.outer(h, a)
    r = np.linalg.norm(rv, axis=1)
    R = float(np.median(r))
    if R <= 0:
        return out
    on = np.abs(r - R) < 0.05 * R
    u, v = _perp_pair(a)
    th = np.unwrap(np.arctan2(X @ v, X @ u))
    # en uzun ardışık helezon koşusu
    best, cur, bs = (0, 0, 0), 0, 0
    for i, o in enumerate(on):
        if o:
            if cur == 0:
                bs = i
            cur += 1
            if cur > best[0]:
                best = (cur, bs, i)
        else:
            cur = 0
    if best[0] < 4:
        return out
    i0, i1 = best[1], best[2]
    seg = np.linalg.norm(np.diff(P, axis=0), axis=1)
    run_len = float(seg[i0:i1].sum())
    turns = abs(float(th[i1] - th[i0])) / TWO_PI
    frac = run_len / Ltot
    hh = h[i0:i1 + 1]
    tt = th[i0:i1 + 1]
    sgn_t = 1.0 if tt[-1] >= tt[0] else -1.0
    sgn_h = 1.0 if hh[-1] >= hh[0] else -1.0
    phi = (tt - tt[0]) * sgn_t
    pitch_loc = np.gradient(hh * sgn_h, phi) * TWO_PI if len(phi) > 2 else np.zeros(1)
    midm = (phi > TWO_PI) & (phi < phi[-1] - TWO_PI)
    pitch = float(np.median(pitch_loc[midm])) if midm.sum() >= 3 else float(np.median(pitch_loc))
    e1 = phi < 0.5 * TWO_PI
    e2 = phi > phi[-1] - 0.5 * TWO_PI
    pe = max(float(np.mean(pitch_loc[e1])), float(np.mean(pitch_loc[e2])))
    closed = bool(turns >= 3.0 and pitch > 1.3 * wire_d and pe < 0.6 * pitch and pe < 1.6 * wire_d)
    mono = float(np.mean(np.diff(hh) * sgn_h > -0.05 * wire_d))
    out.update({
        "turns": turns, "mean_d": 2 * R, "helix_fraction": frac, "axis_point": c, "axis_dir": a * sgn_h,
        "free_length": float(hh.max() - hh.min()) + wire_d, "pitch": pitch, "closed_ends": closed,
        "handedness": "right" if sgn_t * sgn_h > 0 else "left",
    })
    out["has_coil"] = bool(turns >= 1.0 and frac >= 0.3 and mono > 0.9)
    out["is_helix"] = bool(out["has_coil"] and frac >= 0.9)
    return out


# ---------------------------------------------------------------------------
# Otomatik rol
# ---------------------------------------------------------------------------
_SPRING_NAME = re.compile(r"(^|[^a-zçğıöşü])(yay|spring|feder|ressort|molla)", re.IGNORECASE)


def name_says_spring(part) -> bool:
    h = getattr(part, "hints", None) or {}
    if h.get("name_says_spring"):
        return True
    for s in (getattr(part, "name", ""), getattr(part, "file", "")):
        if s and _SPRING_NAME.search(str(s).casefold()):
            return True
    return False


def material_key(part) -> str:
    """Parça malzemesinden tablo anahtarı (çelik/paslanmaz/pirinç/bronz/POM); yoksa yay çeliği."""
    mat = getattr(part, "material", None) or {}
    name = str(mat.get("name", "") if isinstance(mat, dict) else "").casefold()
    if not name:
        return DEFAULT_MATERIAL
    if any(k in name for k in ("302", "304", "316", "17-7", "paslanmaz", "stainless", "inox")):
        return "paslanmaz"
    if any(k in name for k in ("pirinç", "pirinc", "brass", "cuzn")):
        return "pirinc"
    if any(k in name for k in ("bronz", "bronze", "cusn")):
        return "fosfor_bronz"
    if any(k in name for k in ("pom", "acetal", "asetal", "delrin", "polyoxymethylene")):
        return "pom"
    return DEFAULT_MATERIAL


def _spring_params(kind, mat_key, source, wire_d=None, mean_d=None, turns=None, free_length=None,
                   width=None, thickness=None, n_active=None, length=None, **extra) -> dict:
    m = MATERIALS[mat_key]
    k = None
    unit = None
    if kind in ("compression", "extension") and wire_d and mean_d and n_active:
        k, unit = coil_rate(m["G"], wire_d, mean_d, n_active), "N/m"
    elif kind == "torsion" and wire_d and mean_d and turns:
        k, unit = torsion_rate(m["E"], wire_d, mean_d, turns), "N·m/rad"
    elif kind == "leaf" and width and thickness and length:
        k, unit = leaf_rate(m["E"], width, thickness, length), "N/m"
    p = {"wire_d": wire_d, "mean_d": mean_d, "turns": turns, "free_length": free_length,
         "width": width, "thickness": thickness, "material": mat_key,
         "E": m["E"], "G": m["G"], "density": m["density"], "k": k, "source": source,
         "attach": {"start": None, "end": None},
         "kind": kind, "k_unit": unit, "n_active": n_active}
    p.update(extra)
    return p


def _n_active(turns, closed):
    """Etkin sarım: kapalı uç algılanırsa toplam - 2 (her uçta ~1 ölü sarım), değilse toplam."""
    return max(1.0, turns - 2.0) if closed else max(turns, 1e-3)


def auto_role(part, V, F) -> tuple[str, str, dict | None]:
    """Parça için (rol, Türkçe gerekçe, SpringParams | None) önerir.

    Sıra: sabit -> süpürme ipucu (daire profil: saf helis = coil_spring; bacaklı helis ya
    da şekilli tel = wire_spring) -> helis ipucu -> ağdan helezon (fit_coil) -> ince şerit
    ve adında yay geçiyorsa leaf_spring -> rigid.

    Etkin sarım sezgisi: kapalı uçlar (uç adımları orta adımın %60'ından ve 1,6 tel çapından
    küçük) algılanırsa n_active = toplam - 2, aksi halde toplam sarım.
    """
    if getattr(part, "fixed", False):
        return "fixed", "Montajda sabitlenmiş parça.", None
    hints = getattr(part, "hints", None) or {}
    named = name_says_spring(part)
    mk = material_key(part)
    V = np.asarray(V, float).reshape(-1, 3) if V is not None else np.zeros((0, 3))
    F = np.asarray(F, np.int64).reshape(-1, 3) if F is not None else np.zeros((0, 3), np.int64)

    try:
        info = sweep_info(hints)
    except Exception:  # noqa: BLE001
        info = None
    if info is not None:
        P = info["points"]
        if info["shape"] == "circle":
            d = float(info["diameter"])
            w = wire_path_info(P, d)
            plen = polyline_length(P)
            if w["is_helix"]:
                na = _n_active(w["turns"], w["closed_ends"])
                sp = _spring_params("compression", mk, "sw", wire_d=d, mean_d=w["mean_d"],
                                    turns=w["turns"], free_length=w["free_length"], n_active=na,
                                    closed_ends=w["closed_ends"], pitch=w["pitch"],
                                    handedness=w["handedness"])
                return ("coil_spring",
                        f"Süpürme yolu helis şeklinde tel ({_fmt(w['turns'])} sarım, "
                        f"Ø{_fmt(d * 1e3, 2)} mm tel, Ø{_fmt(w['mean_d'] * 1e3, 1)} mm ortalama çap"
                        f"{', kapalı uçlar' if w['closed_ends'] else ''}).", sp)
            if w["has_coil"]:
                sp = _spring_params("torsion", mk, "sw", wire_d=d, mean_d=w["mean_d"],
                                    turns=w["turns"], free_length=w["free_length"],
                                    n_active=w["turns"], handedness=w["handedness"],
                                    wire_length=plen)
                return ("wire_spring",
                        f"Bacaklı helis tel algılandı (mandal/burulma yayı: {_fmt(w['turns'])} sarım, "
                        f"Ø{_fmt(d * 1e3, 2)} mm tel).", sp)
            if d <= 0.1 * plen or named:
                sp = _spring_params("wire", mk, "sw", wire_d=d, wire_length=plen)
                return ("wire_spring",
                        f"Süpürme yolu boyunca şekilli tel (Ø{_fmt(d * 1e3, 2)} mm, "
                        f"{_fmt(plen * 1e3, 1)} mm boy).", sp)
        else:
            wdt, hgt = float(info["width"]), float(info["height"])
            w = wire_path_info(P, min(wdt, hgt))
            if w["is_helix"] or w["has_coil"]:
                deq = math.sqrt(4 * wdt * hgt / math.pi)
                na = _n_active(w["turns"], w["closed_ends"])
                sp = _spring_params("compression", mk, "sw", wire_d=deq, mean_d=w["mean_d"],
                                    turns=w["turns"], free_length=w["free_length"], n_active=na,
                                    closed_ends=w["closed_ends"], profile="rect",
                                    profile_width=wdt, profile_height=hgt)
                return ("coil_spring",
                        f"Dikdörtgen kesitli helis tel ({_fmt(w['turns'])} sarım; eşdeğer Ø"
                        f"{_fmt(deq * 1e3, 2)} mm ile yaklaşıklandı).", sp)
            if named:
                L = polyline_length(P)
                t, b = min(wdt, hgt), max(wdt, hgt)
                sp = _spring_params("leaf", mk, "sw", width=b, thickness=t, length=L,
                                    free_length=L)
                return ("leaf_spring",
                        f"Dikdörtgen profilli süpürme şeridi ({_fmt(b * 1e3, 1)} × "
                        f"{_fmt(t * 1e3, 2)} mm, {_fmt(L * 1e3, 1)} mm boy).", sp)

    hx = hints.get("helix") if isinstance(hints.get("helix"), dict) else None
    fc = None
    if hx and _f(hx.get("diameter")) and _f(hx.get("turns")):
        D = _f(hx.get("diameter"))
        turns = _f(hx.get("turns"))
        pitch = _f(hx.get("pitch")) or 0.0
        d = None
        if len(V) >= 30:
            fc = fit_coil(V, F)
            if fc is not None:
                d = fc["wire_d"]
        if d is None and len(F):
            tri = V[F]
            vol = abs(float(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum()) / 6)
            Lw = turns * math.hypot(math.pi * D, pitch)
            if vol > 0 and Lw > 0:
                d = math.sqrt(4 * vol / (math.pi * Lw))
        if d:
            closed = bool(fc["closed_ends"]) if fc else False
            fl = fc["free_length"] if fc else pitch * turns + d
            na = _n_active(turns, closed)
            sp = _spring_params("compression", mk, "sw", wire_d=d, mean_d=D, turns=turns,
                                free_length=fl, n_active=na, closed_ends=closed, pitch=pitch)
            return ("coil_spring",
                    f"Helis unsuru bulundu ({_fmt(turns)} sarım, Ø{_fmt(d * 1e3, 2)} mm tel).", sp)

    if len(V) >= 30:
        if fc is None:
            try:
                fc = fit_coil(V, F)
            except Exception:  # noqa: BLE001
                fc = None
        if fc is not None and fc["score"] >= 0.5:
            if fc["legs_fraction"] > 0.05:
                sp = _spring_params("torsion", mk, "mesh_fit", wire_d=fc["wire_d"],
                                    mean_d=fc["mean_d"], turns=fc["turns"],
                                    free_length=fc["free_length"], n_active=fc["turns"],
                                    handedness=fc["handedness"], score=fc["score"])
                return ("wire_spring",
                        f"Ağda bacaklı helis tel algılandı ({_fmt(fc['turns'])} sarım, "
                        f"Ø{_fmt(fc['wire_d'] * 1e3, 2)} mm tel).", sp)
            hooked = fc.get("hooks_fraction", 0.0) > 0.05
            na = fc["turns"] if hooked else _n_active(fc["turns"], fc["closed_ends"])
            sp = _spring_params("extension" if hooked else "compression", mk, "mesh_fit",
                                wire_d=fc["wire_d"],
                                mean_d=fc["mean_d"], turns=fc["turns"],
                                free_length=fc["free_length"], n_active=na,
                                closed_ends=fc["closed_ends"], pitch=fc["pitch"],
                                handedness=fc["handedness"], score=fc["score"])
            return ("coil_spring",
                    f"Helis şeklinde tel algılandı ({_fmt(fc['turns'])} sarım, "
                    f"Ø{_fmt(fc['wire_d'] * 1e3, 2)} mm tel"
                    f"{', kapalı uçlar' if fc['closed_ends'] else ''}).", sp)

    sheet_t = _f(hints.get("sheet_thickness"))
    if (named or sheet_t) and len(F) >= 8:
        try:
            fs = fit_strip(V, F, thickness=sheet_t)
        except Exception:  # noqa: BLE001
            fs = None
        if fs is not None:
            if named:
                sp = _spring_params("leaf", mk, "sw" if sheet_t else "mesh_fit",
                                    width=fs["width"], thickness=fs["thickness"],
                                    length=fs["length"], free_length=fs["length"],
                                    score=fs["score"])
                return ("leaf_spring",
                        f"İnce şerit (yaprak yay): {_fmt(fs['width'] * 1e3, 1)} × "
                        f"{_fmt(fs['thickness'] * 1e3, 2)} mm, {_fmt(fs['length'] * 1e3, 1)} mm boy.", sp)
            return ("rigid", "İnce sac parça; adında 'yay' geçmediği için rijit kabul edildi.", None)
    if named:
        return ("rigid", "Adında 'yay' geçiyor ama yay geometrisi bulunamadı; rolü elle seçebilirsiniz.", None)
    return "rigid", "Rijit parça.", None


def spring_geometry(part, V, F, role: str | None = None) -> dict | None:
    """Fizik katmanı için yay geometrisi (parça-yerel).

    coil/wire: {"centerline": (N,3), "wire_d": d, "source": ...}
    leaf:      {"centerline": (N,3), "width": b, "thickness": t, "width_dir": (3,), "source": ...}
    """
    hints = getattr(part, "hints", None) or {}
    info = sweep_info(hints)
    if role in (None, "coil_spring", "wire_spring"):
        if info is not None and info["shape"] == "circle":
            return {"centerline": info["points"], "wire_d": float(info["diameter"]), "source": "sw"}
        fc = fit_coil(V, F) if V is not None and len(V) else None
        if fc is not None:
            return {"centerline": fc["centerline"], "wire_d": fc["wire_d"], "source": "mesh_fit",
                    "axis_point": fc["axis_point"], "axis_dir": fc["axis_dir"]}
        if role is not None:
            return None
    if role in (None, "leaf_spring"):
        if info is not None and info["shape"] == "rect":
            wdt, hgt = float(info["width"]), float(info["height"])
            return {"centerline": info["points"], "width": max(wdt, hgt), "thickness": min(wdt, hgt),
                    "width_dir": None, "source": "sw"}
        fs = fit_strip(V, F, thickness=_f(hints.get("sheet_thickness"))) if V is not None and len(V) else None
        if fs is not None:
            return {"centerline": fs["midline"], "width": fs["width"], "thickness": fs["thickness"],
                    "width_dir": fs["width_dir"], "source": "mesh_fit"}
    return None
