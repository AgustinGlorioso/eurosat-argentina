"""Seleccion espacial y temporal. Funciones puras (sin Earth Engine) para poder probarlas."""
import datetime
import zlib
from collections import Counter

import numpy as np


def haversine_km(lat1, lon1, lats, lons):
    lat1, lon1 = np.radians(lat1), np.radians(lon1)
    lats, lons = np.radians(np.asarray(lats)), np.radians(np.asarray(lons))
    a = np.sin((lats - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lats) * np.sin((lons - lon1) / 2) ** 2
    return 6371.0 * 2 * np.arcsin(np.sqrt(a))


def seleccionar_espacialmente(cands, n, min_km, seed, cap_por_provincia=None, ocupados=None, cuenta_previa=None):
    """Seleccion maximin (farthest-point) con distancia minima y tope por provincia.

    cands: DataFrame con longitude, latitude, province_code. ocupados: DataFrame lon/lat de puntos
    ya tomados (otras regiones, misma clase). Devuelve (indices elegidos en orden, {indice: motivo})."""
    lat, lon = cands["latitude"].to_numpy(), cands["longitude"].to_numpy()
    prov = cands["province_code"].to_numpy()
    dmin = np.full(len(cands), np.inf)
    if ocupados is not None:
        for _, o in ocupados.iterrows():
            dmin = np.minimum(dmin, haversine_km(o["latitude"], o["longitude"], lat, lon))
    motivo = {}
    vivos = np.ones(len(cands), dtype=bool)
    cerca = dmin < min_km
    vivos &= ~cerca
    for i in np.flatnonzero(cerca):
        motivo[cands.index[i]] = "too_close"
    elegidos, por_prov = [], Counter(cuenta_previa or {})   # cuenta_previa: parches ya tomados por provincia (cuentan para el tope)
    rng = np.random.default_rng(seed)
    while len(elegidos) < n and vivos.any():
        if not elegidos and not np.isfinite(dmin[vivos]).any():
            i = rng.choice(np.flatnonzero(vivos))  # primer punto: aleatorio con semilla
        else:
            cand = np.flatnonzero(vivos)
            i = cand[np.argmax(dmin[cand])]  # el mas lejano de lo ya elegido
        elegidos.append(cands.index[i])
        por_prov[prov[i]] += 1
        vivos[i] = False
        dmin = np.minimum(dmin, haversine_km(lat[i], lon[i], lat, lon))
        for j in np.flatnonzero(vivos & (dmin < min_km)):
            vivos[j] = False
            motivo[cands.index[j]] = "too_close"
        if cap_por_provincia is not None and por_prov[prov[i]] >= cap_por_provincia:
            for j in np.flatnonzero(vivos & (prov == prov[i])):
                vivos[j] = False
                motivo[cands.index[j]] = "province_cap"
    for i in np.flatnonzero(vivos):
        motivo[cands.index[i]] = "not_needed"
    return elegidos, motivo


def seleccionar_kmeans_balanceado(cands, n, min_km, seed, cap_por_provincia=None, ocupados=None, iteraciones=40,
                                  cuenta_previa=None):
    """Seleccion espacialmente balanceada: agrupa los candidatos en n grupos geograficos (k-means++ con
    semilla) y toma un candidato al azar por grupo, respetando distancia minima y tope por provincia.
    Si algun grupo no puede aportar, se completa con el resto de candidatos elegibles al azar.

    Reemplaza al maximin, que arrastraba la muestra hacia el borde de la region (ver docs/SELECTION.md).
    Misma firma y retorno que seleccionar_espacialmente."""
    lat, lon = cands["latitude"].to_numpy(), cands["longitude"].to_numpy()
    prov = cands["province_code"].to_numpy()
    dmin = np.full(len(cands), np.inf)
    if ocupados is not None:
        for _, o in ocupados.iterrows():
            dmin = np.minimum(dmin, haversine_km(o["latitude"], o["longitude"], lat, lon))
    rng = np.random.default_rng(seed)
    elegibles = np.flatnonzero(dmin >= min_km)
    elegidos, por_prov = [], Counter(cuenta_previa or {})

    def intentar(i):
        nonlocal dmin
        if i in elegidos or dmin[i] < min_km:
            return False
        if cap_por_provincia is not None and por_prov[prov[i]] >= cap_por_provincia:
            return False
        elegidos.append(int(i))
        por_prov[prov[i]] += 1
        dmin = np.minimum(dmin, haversine_km(lat[i], lon[i], lat, lon))
        return True

    if len(elegibles) and n > 0:
        k = min(n, len(elegibles))
        x = np.c_[lon * np.cos(np.radians(lat.mean())), lat][elegibles]
        cen = [x[rng.integers(len(x))]]
        for _ in range(k - 1):  # inicializacion k-means++
            d2 = np.min([((x - c) ** 2).sum(1) for c in cen], axis=0)
            cen.append(x[rng.choice(len(x), p=d2 / d2.sum())] if d2.sum() > 0 else x[rng.integers(len(x))])
        cen = np.array(cen)
        for _ in range(iteraciones):
            lab = np.argmin(((x[:, None] - cen[None]) ** 2).sum(2), axis=1)
            cen = np.array([x[lab == g].mean(0) if (lab == g).any() else cen[g] for g in range(k)])
        lab = np.argmin(((x[:, None] - cen[None]) ** 2).sum(2), axis=1)
        for g in rng.permutation(k):  # un candidato al azar por grupo
            for j in rng.permutation(np.flatnonzero(lab == g)):
                if intentar(elegibles[j]):
                    break
        for i in rng.permutation(elegibles):  # completado hasta n
            if len(elegidos) >= n:
                break
            intentar(i)

    motivo = {}
    for i in range(len(cands)):
        if i in elegidos:
            continue
        if dmin[i] < min_km:
            motivo[cands.index[i]] = "too_close"
        elif cap_por_provincia is not None and por_prov[prov[i]] >= cap_por_provincia:
            motivo[cands.index[i]] = "province_cap"
        else:
            motivo[cands.index[i]] = "not_needed"
    return [cands.index[i] for i in elegidos], motivo


METODOS_SELECCION = {"maximin": seleccionar_espacialmente, "kmeans_balanced": seleccionar_kmeans_balanceado}


def estaciones_balanceadas(n, estaciones, region_id, class_name):
    """Reparte n parches en las estaciones con diferencia <= 1 entre ellas. El orden de reparto del
    resto rota de forma estable segun (region, clase) para que el piloto no sesgue hacia una estacion."""
    nombres = list(estaciones)
    inicio = zlib.crc32(f"{region_id}|{class_name}".encode()) % len(nombres)
    return [nombres[(inicio + i) % len(nombres)] for i in range(n)]


def estacion_de_mes(mes, estaciones):
    for nombre, meses in estaciones.items():
        if mes in meses:
            return nombre
    raise ValueError(f"mes {mes} fuera de las estaciones")


def _mes(opcion):
    return datetime.datetime.fromtimestamp(opcion["time"] / 1000, datetime.timezone.utc).month


def elegir_escena(opciones, estacion_objetivo, patch_id, estaciones, max_invalida, cap_por_escena,
                  usos_escena, conteo_estaciones):
    """Elige la escena del parche. Devuelve (opcion, estacion_usada, reasignada) o None.

    - cubre el parche completo y su fraccion invalida (nubes/sombras/sin dato) <= max_invalida;
    - respeta el tope de parches por escena;
    - maximiza la fraccion valida; desempate determinista por crc32(patch_id|escena);
    - si la estacion objetivo no tiene escena valida, prueba las demas empezando por la menos
      representada (nunca se relaja el umbral de nubes)."""
    orden = [estacion_objetivo] + sorted((e for e in estaciones if e != estacion_objetivo),
                                         key=lambda e: (conteo_estaciones.get(e, 0), e))
    for est in orden:
        validas = [o for o in opciones
                   if o.get("covers") and _mes(o) in estaciones[est]
                   and (1 - (o.get("valid") or 0)) <= max_invalida
                   and usos_escena.get(o["s2_id"], 0) < cap_por_escena]
        if validas:
            mejor = min(validas, key=lambda o: (-(o["valid"] or 0),
                                                zlib.crc32(f"{patch_id}|{o['s2_id']}".encode())))
            return mejor, est, est != estacion_objetivo
    return None
