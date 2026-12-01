from collections import Counter

import numpy as np
import pandas as pd

from argentina_patches.selection import haversine_km, seleccionar_espacialmente, seleccionar_kmeans_balanceado


def _cands(n=400, seed=0):
    rng = np.random.default_rng(seed)
    return pd.DataFrame({"longitude": rng.uniform(-62, -54, n), "latitude": rng.uniform(-33, -25, n),
                         "province_code": rng.choice(["18", "30", "54"], n)})


def _separados(c, el, km):
    p = c.loc[el]
    for i, (la, lo) in enumerate(zip(p.latitude, p.longitude)):
        d = haversine_km(la, lo, p.latitude.to_numpy(), p.longitude.to_numpy())
        d[i] = np.inf
        assert d.min() >= km


def test_distancia_cap_y_determinismo():
    c = _cands()
    el, _ = seleccionar_kmeans_balanceado(c, 20, 10, 42, cap_por_provincia=10)
    assert len(el) == 20 and len(set(el)) == 20
    _separados(c, el, 10)
    assert max(Counter(c.loc[el, "province_code"]).values()) <= 10
    assert el == seleccionar_kmeans_balanceado(c, 20, 10, 42, cap_por_provincia=10)[0]
    assert el != seleccionar_kmeans_balanceado(c, 20, 10, 43, cap_por_provincia=10)[0]


def test_completa_cuando_el_tope_vacia_grupos():
    c = _cands()
    c["province_code"] = np.where(c.longitude < -58, "18", np.where(c.latitude < -29, "30", "54"))
    el, motivo = seleccionar_kmeans_balanceado(c, 20, 10, 42, cap_por_provincia=8)
    assert len(el) == 20 and max(Counter(c.loc[el, "province_code"]).values()) <= 8
    assert "province_cap" in motivo.values()


def test_ocupados_y_escasez():
    c = _cands()
    ocupados = c.iloc[:5][["longitude", "latitude"]]
    el, _ = seleccionar_kmeans_balanceado(c, 20, 10, 42, ocupados=ocupados)
    assert not set(el) & set(c.index[:5])
    for i in el:
        d = haversine_km(c.latitude[i], c.longitude[i], ocupados.latitude.to_numpy(), ocupados.longitude.to_numpy())
        assert d.min() >= 10
    assert len(seleccionar_kmeans_balanceado(_cands(5), 20, 10, 42)[0]) <= 5  # escasez: se informa, no se rellena


def _km_al_borde(df):
    # region rectangular lon [-62,-54], lat [-33,-25]; grados -> km aprox.
    dx = np.minimum(df.longitude + 62, -54 - df.longitude) * 111 * np.cos(np.radians(29))
    dy = np.minimum(df.latitude + 33, -25 - df.latitude) * 111
    return np.minimum(dx, dy)


def test_kmeans_no_arrastra_a_la_periferia_y_maximin_si():
    """Regresion del hallazgo del dry-run: maximin elige mucho mas cerca del borde que los candidatos."""
    km, mm, base = [], [], []
    for sd in range(8):
        c = _cands(1000, seed=sd)
        base.append(np.median(_km_al_borde(c)))
        km.append(np.median(_km_al_borde(c.loc[seleccionar_kmeans_balanceado(c, 20, 10, sd)[0]])))
        mm.append(np.median(_km_al_borde(c.loc[seleccionar_espacialmente(c, 20, 10, sd)[0]])))
    assert np.mean(km) > 0.75 * np.mean(base)
    assert np.mean(mm) < 0.6 * np.mean(base)
