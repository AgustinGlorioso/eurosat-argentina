import datetime
from collections import Counter

import numpy as np
import pandas as pd

from argentina_patches.config import load_config
from argentina_patches.selection import (elegir_escena, estaciones_balanceadas, haversine_km,
                                         seleccionar_espacialmente)

EST = load_config()[0]["sampling"]["seasons"]


def _cands(n=300, seed=0):
    rng = np.random.default_rng(seed)
    return pd.DataFrame({"longitude": rng.uniform(-62, -54, n), "latitude": rng.uniform(-33, -25, n),
                         "province_code": rng.choice(["18", "30", "54"], n)})


def test_distancia_minima_respetada():
    c = _cands()
    el, _ = seleccionar_espacialmente(c, 20, 10, seed=42)
    p = c.loc[el]
    for i, (la, lo) in enumerate(zip(p.latitude, p.longitude)):
        d = haversine_km(la, lo, p.latitude.to_numpy(), p.longitude.to_numpy())
        d[i] = np.inf
        assert d.min() >= 10


def test_determinista_con_semilla():
    c = _cands()
    assert seleccionar_espacialmente(c, 20, 10, 42)[0] == seleccionar_espacialmente(c, 20, 10, 42)[0]


def test_tope_por_provincia():
    c = _cands()
    el, motivo = seleccionar_espacialmente(c, 20, 10, 42, cap_por_provincia=10)
    assert max(Counter(c.loc[el, "province_code"]).values()) <= 10
    c2 = c[c.province_code == "54"].reset_index(drop=True)  # una sola provincia: el tope limita el total
    el2, motivo2 = seleccionar_espacialmente(c2, 20, 10, 42, cap_por_provincia=10)
    assert len(el2) == 10 and "province_cap" in motivo2.values()


def test_ocupados_otra_region_cuentan():
    c = _cands()
    ocupados = c.iloc[[0]][["longitude", "latitude"]]
    el, motivo = seleccionar_espacialmente(c, 20, 10, 42, ocupados=ocupados)
    assert c.index[0] not in el


def test_escasez_se_informa_no_se_rellena():
    c = _cands(5)
    el, _ = seleccionar_espacialmente(c, 20, 10, 42)
    assert len(el) <= 5


def test_estaciones_balanceadas():
    s = estaciones_balanceadas(20, EST, "Litoral", "Forest")
    assert set(Counter(s).values()) == {5}
    s5 = Counter(estaciones_balanceadas(5, EST, "Litoral", "Forest"))
    assert max(s5.values()) - min(s5.values() or [0]) <= 1 and sum(s5.values()) == 5
    assert estaciones_balanceadas(5, EST, "Litoral", "Forest") == estaciones_balanceadas(5, EST, "Litoral", "Forest")


def _op(sid, mes, valid=1.0, covers=True):
    t = int(datetime.datetime(2024, mes, 15, tzinfo=datetime.timezone.utc).timestamp() * 1000)
    return {"s2_id": sid, "time": t, "valid": valid, "covers": covers}


def test_elegir_escena_mejor_valida_en_estacion():
    ops = [_op("a", 1, 0.995), _op("b", 2, 1.0), _op("c", 7, 1.0)]
    o, est, reasig = elegir_escena(ops, "DEF", "p1", EST, 0.01, 2, {}, {})
    assert (o["s2_id"], est, reasig) == ("b", "DEF", False)


def test_elegir_escena_no_relaja_umbral_y_reasigna():
    ops = [_op("a", 1, 0.90), _op("c", 7, 1.0)]  # DEF solo tiene escena con 10 % invalido
    o, est, reasig = elegir_escena(ops, "DEF", "p1", EST, 0.01, 2, {}, {"JJA": 0})
    assert (o["s2_id"], est, reasig) == ("c", "JJA", True)
    assert elegir_escena([_op("a", 1, 0.90)], "DEF", "p1", EST, 0.01, 2, {}, {}) is None


def test_tope_por_escena_y_cobertura():
    ops = [_op("a", 1, 1.0), _op("b", 2, 0.999), _op("x", 1, 1.0, covers=False)]
    o, *_ = elegir_escena(ops, "DEF", "p1", EST, 0.01, 2, {"a": 2}, {})
    assert o["s2_id"] == "b"


def test_desempate_determinista():
    ops = [_op("a", 1), _op("b", 2)]
    r1 = elegir_escena(ops, "DEF", "p1", EST, 0.01, 2, {}, {})
    assert r1 == elegir_escena(list(reversed(ops)), "DEF", "p1", EST, 0.01, 2, {}, {})
