"""Candidatos reales para SeaLake, River, Highway, Residential e Industrial a partir de OpenStreetMap + WorldCover.
SOLO LECTURA: baja geometrias de OSM (Overpass), genera puntos candidatos, mide en Earth Engine la fraccion de agua /
construido de cada huella 64x64 y cuenta cuantos parches separados >= 10 km podrian salir. No descarga imagenes S2 ni
toca el manifiesto. Las partes puras estan probadas (tests/test_candidatos_osm.py); Overpass y Earth Engine, no.

Los criterios de aceptacion provisionales (CRITERIOS) salen de la referencia espectral de EuroSAT
(docs/DISPONIBILIDAD_5_CLASES.md), no de Argentina."""
import gzip
import json
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd

from .disponibilidad import ENDPOINTS_OVERPASS

M_POR_GRADO_LAT = 110574.0
M_POR_GRADO_LON_EC = 111320.0
RADIO_TIERRA_KM = 6371.0088

# cat = clave de CONSULTAS_OSM; modo: 'lineas' (out geom) o 'poligonos' (out center bb); paso_m: separacion de puntos en lineas
CLASES_V7 = {
    "Highway": {"cat": "highway_motorway", "modo": "lineas", "paso_m": 2000},
    "River": {"cat": "waterway_river", "modo": "lineas", "paso_m": 3000},
    "SeaLake": {"cat": "natural_water_lake_reservoir", "modo": "poligonos"},
    "Industrial": {"cat": "landuse_industrial", "modo": "poligonos"},
    "Residential": {"cat": "landuse_residential", "modo": "poligonos"},
}

# Criterios provisionales (fraccion de la huella de 640 m medida en WorldCover v200: agua = clase 80, construido = 50).
# River: cuantiles 10-90 % de EuroSAT (0,11-0,57). SeaLake: q10 de EuroSAT = 0,95 -> se usa 0,90. Highway: sin agua y
# no dominado por construido (EuroSAT Highway: agua q90 = 0,09). Residential/Industrial: se reportan tres umbrales.
CRITERIOS = {
    "River": [("agua_0.11_0.57", lambda d: d.agua.between(0.11, 0.57))],
    "SeaLake": [("agua>=0.9", lambda d: d.agua >= 0.9)],
    "Highway": [("sin_filtro", lambda d: d.agua >= 0), ("agua<=0.1_y_const<=0.5", lambda d: (d.agua <= 0.1) & (d.construido <= 0.5))],
    "Industrial": [(f"const>={u}", (lambda u: lambda d: d.construido >= u)(u)) for u in (0.3, 0.5, 0.7)],
    "Residential": [(f"const>={u}", (lambda u: lambda d: d.construido >= u)(u)) for u in (0.3, 0.5, 0.7)],
}


# ------------------------------------------------------------------ Overpass con cache en disco
def consulta_geometria(iso, cuerpo, modo, timeout=300):
    salida = "out geom;" if modo == "lineas" else "out center bb;"
    return f'[out:json][timeout:{timeout}];area["ISO3166-2"="{iso}"]->.a;({cuerpo});{salida}'


def elementos_overpass(iso, cuerpo, modo, cache_dir, nombre, endpoints=ENDPOINTS_OVERPASS, intentos=2, pausa=20,
                       timeout=300, log=print):
    """Devuelve (lista de elementos, error). Lee/escribe un cache .json.gz por (provincia, categoria): reanudable.
    Una respuesta con 'remark' de error/timeout NO se cachea."""
    import requests
    cache = Path(cache_dir) / f"{iso}__{nombre}.json.gz"
    if cache.exists():
        with gzip.open(cache, "rt", encoding="utf-8") as f:
            return json.load(f), ""
    q = consulta_geometria(iso, cuerpo, modo, timeout)
    err = ""
    for k in range(intentos):
        for url in endpoints:
            try:
                r = requests.post(url, data={"data": q}, timeout=timeout + 60,
                                  headers={"User-Agent": "tpf-eurosat-argentina/0.1 (candidatos academico)"})
                if r.status_code == 200:
                    j = r.json()
                    remark = str(j.get("remark", "")).lower()
                    if "error" in remark or "timed out" in remark or "out of memory" in remark:
                        err = "timeout/ram de Overpass"
                        continue
                    cache.parent.mkdir(parents=True, exist_ok=True)
                    tmp = cache.with_suffix(".tmp")
                    with gzip.open(tmp, "wt", encoding="utf-8") as f:
                        json.dump(j.get("elements", []), f)
                    tmp.replace(cache)
                    return j.get("elements", []), ""
                err = f"HTTP {r.status_code}"
            except Exception as e:  # noqa: BLE001
                err = type(e).__name__
        log(f"    reintento tras error: {err}")
        time.sleep(pausa * (k + 1))
    return [], err


# ------------------------------------------------------------------ Geometria (puro)
def longitud_m(lon, lat):
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    if len(lon) < 2:
        return 0.0
    dx = np.diff(lon) * M_POR_GRADO_LON_EC * np.cos(np.radians((lat[1:] + lat[:-1]) / 2))
    dy = np.diff(lat) * M_POR_GRADO_LAT
    return float(np.hypot(dx, dy).sum())


def puntos_en_linea(lon, lat, paso_m):
    """Puntos equiespaciados cada `paso_m` a lo largo de una polilinea (el primero a paso_m/2). Aproximacion plana."""
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    if len(lon) < 2:
        return np.array([]), np.array([])
    dx = np.diff(lon) * M_POR_GRADO_LON_EC * np.cos(np.radians((lat[1:] + lat[:-1]) / 2))
    dy = np.diff(lat) * M_POR_GRADO_LAT
    seg = np.hypot(dx, dy)
    acum = np.concatenate([[0.0], np.cumsum(seg)])
    total = acum[-1]
    if total <= 0:
        return np.array([]), np.array([])
    d = np.arange(paso_m / 2, total, paso_m) if total > paso_m / 2 else np.array([total / 2])
    return np.interp(d, acum, lon), np.interp(d, acum, lat)


def puntos_de_elementos_lineas(elementos, paso_m):
    """DataFrame (osm_id, longitude, latitude) + longitud total en metros."""
    filas, total = [], 0.0
    for e in elementos:
        g = e.get("geometry")
        if not g:
            continue
        lon = [p["lon"] for p in g]; lat = [p["lat"] for p in g]
        total += longitud_m(lon, lat)
        lo, la = puntos_en_linea(lon, lat, paso_m)
        filas += [(e.get("id"), float(a), float(b)) for a, b in zip(lo, la)]
    return pd.DataFrame(filas, columns=["osm_id", "longitude", "latitude"]), total


def puntos_de_elementos_poligonos(elementos):
    """DataFrame (osm_id, longitude, latitude, ancho_m, alto_m) con el centro y la caja de cada elemento."""
    filas = []
    for e in elementos:
        c, b = e.get("center"), e.get("bounds")
        if not b:
            continue
        if not c:      # `out center bb` de Overpass a veces entrega solo la caja: usar su centro
            c = {"lat": (b["minlat"] + b["maxlat"]) / 2, "lon": (b["minlon"] + b["maxlon"]) / 2}
        ancho = (b["maxlon"] - b["minlon"]) * M_POR_GRADO_LON_EC * math.cos(math.radians(c["lat"]))
        alto = (b["maxlat"] - b["minlat"]) * M_POR_GRADO_LAT
        filas.append((e.get("id"), c["lon"], c["lat"], ancho, alto))
    return pd.DataFrame(filas, columns=["osm_id", "longitude", "latitude", "ancho_m", "alto_m"])


def dentro_de_region(df, geom):
    """Filtra los puntos cuyo centro cae dentro del poligono de muestreo (ya tiene >= 500 m de margen interno)."""
    import shapely
    if df.empty:
        return df
    return df[shapely.contains_xy(geom, df.longitude.to_numpy(), df.latitude.to_numpy())].reset_index(drop=True)


def separados_voraz(lon, lat, dist_km, intentos=5, seed=42):
    """Cuenta parches con centros separados >= dist_km (seleccion voraz aleatoria; cota INFERIOR del maximo posible).
    Devuelve los indices elegidos de la mejor corrida."""
    from scipy.spatial import cKDTree
    lon, lat = np.radians(np.asarray(lon, float)), np.radians(np.asarray(lat, float))
    n = len(lon)
    if n == 0:
        return []
    xyz = np.column_stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)])
    radio = 2 * math.sin(dist_km / (2 * RADIO_TIERRA_KM))          # distancia de cuerda equivalente
    arbol = cKDTree(xyz)
    mejor = []
    rng = np.random.default_rng(seed)
    for _ in range(intentos):
        orden = rng.permutation(n)
        quitado = np.zeros(n, bool)
        elegidos = []
        for i in orden:
            if quitado[i]:
                continue
            elegidos.append(int(i))
            quitado[arbol.query_ball_point(xyz[i], radio)] = True
        if len(elegidos) > len(mejor):
            mejor = elegidos
    return mejor


def alcanzable_con_tope(separados_por_provincia, tope):
    """Suma de min(tope, n_provincia); sin tope = suma simple (aproximacion: ignora distancias entre provincias)."""
    return int(sum(min(n, tope) if tope else n for n in separados_por_provincia.values()))


def muestrear(df, max_puntos, seed=42):
    return df if len(df) <= max_puntos else df.sample(max_puntos, random_state=seed).reset_index(drop=True)


# ------------------------------------------------------------------ Earth Engine
def medir_fracciones_wc(df, lote=200, log=print):
    """Fraccion de agua (WorldCover 80) y construido (50) en la huella 64x64 de cada punto. NO probado localmente."""
    import ee
    from .ee_ops import con_reintentos
    from .grid import patch_polygon_lonlat
    wc = ee.ImageCollection("ESA/WorldCover/v200").first().select("Map")
    proj = wc.projection()
    wc = wc.unmask(0)
    img = ee.Image.cat([wc.eq(80).rename("agua"), wc.eq(50).rename("construido")]).toFloat()
    out = {}
    for ini in range(0, len(df), lote):
        trozo = df.iloc[ini:ini + lote]
        fc = ee.FeatureCollection([
            ee.Feature(ee.Geometry.Polygon([patch_polygon_lonlat(lo, la)], None, False), {"i": int(i)})
            for i, lo, la in zip(trozo.index, trozo.longitude, trozo.latitude)])
        red = img.reduceRegions(collection=fc, reducer=ee.Reducer.mean(), scale=10, crs=proj, tileScale=4)
        for f in con_reintentos(lambda: red.getInfo())["features"]:
            p = f["properties"]
            out[p["i"]] = (p.get("agua"), p.get("construido"))
        log(f"    medidos {min(ini + lote, len(df))}/{len(df)}")
    d = df.copy()
    d["agua"] = [out.get(int(i), (None, None))[0] for i in d.index]
    d["construido"] = [out.get(int(i), (None, None))[1] for i in d.index]
    return d


# ------------------------------------------------------------------ Extracto de Geofabrik (alternativa a Overpass)
PBF_URL = "https://download.geofabrik.de/south-america/argentina-latest.osm.pbf"
FILTROS_OSMIUM = ["w/highway=motorway", "w/waterway=river", "nwr/natural=water", "nwr/landuse=industrial",
                  "nwr/landuse=residential"]


def categoria_de_feature(props, tipo_geom):
    """Categoria (clave de CONSULTAS_OSM) de un feature exportado por `osmium export`, o None."""
    lineal = tipo_geom in ("LineString", "MultiLineString")
    pol = tipo_geom in ("Polygon", "MultiPolygon")
    if lineal and props.get("highway") == "motorway":
        return "highway_motorway"
    if lineal and props.get("waterway") == "river":
        return "waterway_river"
    if pol and props.get("natural") == "water" and props.get("water") in ("lake", "reservoir"):
        return "natural_water_lake_reservoir"
    if pol and props.get("landuse") == "industrial":
        return "landuse_industrial"
    if pol and props.get("landuse") == "residential":
        return "landuse_residential"
    return None


def _partes_lineales(geom):
    return [geom["coordinates"]] if geom["type"] == "LineString" else list(geom["coordinates"])


def _anillos_exteriores(geom):
    pols = [geom["coordinates"]] if geom["type"] == "Polygon" else list(geom["coordinates"])
    return [p[0] for p in pols if p]


def elementos_de_feature(feat, fid, provincias):
    """Convierte un feature en elementos con el mismo formato que las respuestas de Overpass.
    `provincias` = {iso: shapely geom}. Las lineas se parten donde cambian de provincia (cada vertice se asigna a su
    provincia); los poligonos se asignan por su centro. Devuelve lista de (iso, categoria, elemento)."""
    import shapely
    geom, props = feat.get("geometry"), feat.get("properties") or {}
    if not geom:
        return []
    cat = categoria_de_feature(props, geom["type"])
    if cat is None:
        return []
    salida = []
    if geom["type"] in ("LineString", "MultiLineString"):
        for parte in _partes_lineales(geom):
            xy = np.asarray(parte, float)
            if len(xy) < 2:
                continue
            etiqueta = np.full(len(xy), "", dtype=object)
            for iso, g in provincias.items():
                minx, miny, maxx, maxy = g.bounds
                if xy[:, 0].max() < minx or xy[:, 0].min() > maxx or xy[:, 1].max() < miny or xy[:, 1].min() > maxy:
                    continue
                dentro = shapely.contains_xy(g, xy[:, 0], xy[:, 1]) & (etiqueta == "")
                etiqueta[dentro] = iso
            i = 0
            while i < len(xy):
                j = i
                while j + 1 < len(xy) and etiqueta[j + 1] == etiqueta[i]:
                    j += 1
                if etiqueta[i] != "":
                    fin = min(j + 1, len(xy) - 1)            # incluye el vertice que cruza el limite
                    if fin > i:
                        salida.append((etiqueta[i], cat, {"id": fid, "geometry": [{"lat": float(y), "lon": float(x)} for x, y in xy[i:fin + 1]]}))
                i = j + 1
    else:
        pts = np.vstack([np.asarray(a, float) for a in _anillos_exteriores(geom)])
        minx, miny = pts.min(0); maxx, maxy = pts.max(0)
        cx, cy = (minx + maxx) / 2, (miny + maxy) / 2
        for iso, g in provincias.items():
            if shapely.contains_xy(g, [cx], [cy])[0]:
                salida.append((iso, cat, {"id": fid, "center": {"lat": float(cy), "lon": float(cx)},
                                          "bounds": {"minlat": float(miny), "minlon": float(minx), "maxlat": float(maxy), "maxlon": float(maxx)}}))
                break
    return salida


def convertir_geojsonseq(ruta, provincias, cache_dir, log=print):
    """Lee el GeoJSON-seq de osmium y escribe un cache `<iso>__<categoria>.json.gz` por provincia y categoria
    (vacio si no hay elementos). No sobrescribe caches existentes (p. ej. los obtenidos por Overpass)."""
    from .disponibilidad import CONSULTAS_OSM
    acum = {}
    n = 0
    with open(ruta, encoding="utf-8") as f:
        for linea in f:
            linea = linea.strip().lstrip("\x1e")
            if not linea:
                continue
            n += 1
            for iso, cat, el in elementos_de_feature(json.loads(linea), n, provincias):
                acum.setdefault((iso, cat), []).append(el)
            if n % 100000 == 0:
                log(f"    {n} features leidos")
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    escritos, saltados = 0, 0
    for iso in provincias:
        for cat in CONSULTAS_OSM:
            if cat not in {d["cat"] for d in CLASES_V7.values()}:
                continue
            dest = cache_dir / f"{iso}__{cat}.json.gz"
            if dest.exists():
                saltados += 1
                continue
            tmp = dest.with_suffix(".tmp")
            with gzip.open(tmp, "wt", encoding="utf-8") as g:
                json.dump(acum.get((iso, cat), []), g)
            tmp.replace(dest)
            escritos += 1
    return {"features": n, "caches_escritos": escritos, "caches_existentes": saltados,
            "elementos": {f"{k[0]}__{k[1]}": len(v) for k, v in sorted(acum.items())}}
