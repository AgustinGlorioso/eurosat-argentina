"""Disponibilidad de fuentes para las 5 clases EuroSAT que MapBiomas no cubre (SeaLake, River, Highway,
Residential, Industrial). SOLO LECTURA: cuenta candidatos posibles; no descarga imagenes ni toca el manifiesto.

Las partes puras (indices espectrales, consultas Overpass, teselas) estan probadas en tests/test_disponibilidad.py.
Las funciones que usan Earth Engine u Overpass (contar_celdas_ee, consultar_overpass) NO estan probadas
localmente: requieren red/credenciales (Colab)."""
import json
import math
import time

import numpy as np
import pandas as pd

# Orden de bandas EuroSAT-MS (B1..B12, B8A al final)
I_B3, I_B4, I_B8, I_B11 = 2, 3, 7, 10

# Codigo INDEC (in1 del IGN) -> ISO 3166-2 de OpenStreetMap
ISO_PROVINCIA = {"06": "AR-B", "02": "AR-C", "18": "AR-W", "22": "AR-H", "30": "AR-E", "34": "AR-P",
                 "54": "AR-N", "82": "AR-S"}

# nombre -> cuerpo de consulta Overpass (sobre el area .a). Solo se pide el conteo.
CONSULTAS_OSM = {
    "highway_motorway": 'way["highway"="motorway"](area.a);',
    "highway_motorway_trunk_primary": 'way["highway"~"^(motorway|trunk|primary)$"](area.a);',
    "landuse_industrial": 'nwr["landuse"="industrial"](area.a);',
    "landuse_residential": 'nwr["landuse"="residential"](area.a);',
    "waterway_river": 'way["waterway"="river"](area.a);',
    "natural_water_lake_reservoir": 'nwr["natural"="water"]["water"~"^(lake|reservoir)$"](area.a);',
    "natural_coastline": 'way["natural"="coastline"](area.a);',
}

ENDPOINTS_OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter")


# ---------------------------------------------------------------- Overpass
def consulta_overpass(iso, cuerpo, timeout=180):
    return f'[out:json][timeout:{timeout}];area["ISO3166-2"="{iso}"]->.a;({cuerpo});out count;'


def total_overpass(respuesta):
    """Total de elementos de una respuesta `out count` (None si no tiene el formato esperado)."""
    remark = str(respuesta.get("remark", "")).lower()
    if "error" in remark or "timed out" in remark or "out of memory" in remark:
        return None                                  # Overpass responde 200 con elementos vacios si se agota el tiempo
    for e in respuesta.get("elements", []):
        if e.get("type") == "count":
            return int(e["tags"]["total"])
    return None


def consultar_overpass(iso, cuerpo, endpoints=ENDPOINTS_OVERPASS, intentos=3, pausa=15, timeout=180):
    """Devuelve (total o None, mensaje de error o ''). No lanza: un fallo no debe abortar el lote."""
    import requests
    q = consulta_overpass(iso, cuerpo, timeout)
    err = ""
    for k in range(intentos):
        for url in endpoints:
            try:
                r = requests.post(url, data={"data": q}, timeout=timeout + 30,
                                  headers={"User-Agent": "tpf-eurosat-argentina/0.1 (conteo academico)"})
                if r.status_code == 200:
                    t = total_overpass(r.json())
                    if t is not None:
                        return t, ""
                    err = "respuesta sin conteo"
                else:
                    err = f"HTTP {r.status_code}"
            except Exception as e:  # noqa: BLE001
                err = type(e).__name__
        time.sleep(pausa * (k + 1))
    return None, err


# ---------------------------------------------------------------- Referencia espectral de EuroSAT
def indices_eurosat(X, ndvi_max_sin_veg=0.2):
    """Por parche (n,13,64,64) -> fracciones de pixeles: agua (NDWI y MNDWI > 0), sin vegetacion ni agua (proxy de
    construido/suelo desnudo) y NDVI mediano. Son indices de DN L1C: sirven para comparar clases, no son
    reflectancias. Se calculan sobre EuroSAT (no sobre Argentina) para fijar reglas antes de mirar Argentina."""
    X = X.astype(np.float32)
    eps = 1e-6
    b3, b4, b8, b11 = X[:, I_B3], X[:, I_B4], X[:, I_B8], X[:, I_B11]
    ndwi = (b3 - b8) / (b3 + b8 + eps)
    mndwi = (b3 - b11) / (b3 + b11 + eps)
    ndvi = (b8 - b4) / (b8 + b4 + eps)
    agua = (ndwi > 0) | (mndwi > 0)
    sin_veg = (ndvi < ndvi_max_sin_veg) & ~agua
    n = X.shape[0]
    return pd.DataFrame({
        "frac_agua": agua.reshape(n, -1).mean(1), "frac_ndwi": (ndwi > 0).reshape(n, -1).mean(1),
        "frac_sin_veg": sin_veg.reshape(n, -1).mean(1), "ndvi_mediano": np.median(ndvi.reshape(n, -1), axis=1)})


def resumen_referencia(indices, clases, cuantiles=(0.1, 0.25, 0.5, 0.75, 0.9)):
    """Cuantiles por clase de cada indice (tabla larga: clase, indice, q10..q90, n)."""
    filas = []
    for cl in sorted(set(clases)):
        sub = indices[np.asarray(clases) == cl]
        for col in sub.columns:
            fila = {"clase": cl, "indice": col, "n": len(sub)}
            fila.update({f"q{int(q * 100)}": round(float(sub[col].quantile(q)), 3) for q in cuantiles})
            filas.append(fila)
    return pd.DataFrame(filas)


# ---------------------------------------------------------------- Earth Engine
def teselas(bounds, paso=2.0):
    """Rectangulos (w, s, e, n) de `paso` grados que cubren `bounds` = (w, s, e, n)."""
    w, s, e, n = bounds
    out = []
    for i in range(int(math.ceil((e - w) / paso))):
        for j in range(int(math.ceil((n - s) / paso))):
            out.append((w + i * paso, s + j * paso, min(w + (i + 1) * paso, e), min(s + (j + 1) * paso, n)))
    return out


def _fraccion_640(img_bin, proj_comun, escala=640, max_pixels=8192):
    import ee
    return (img_bin.unmask(0).reduceResolution(ee.Reducer.mean(), maxPixels=max_pixels)
            .reproject(proj_comun))


def capas_binarias(cfg):
    """Capas binarias (1 = clase) de WorldCover, JRC GSW y MapBiomas. IDs y bandas de los catalogos de Earth Engine
    (WorldCover v200 clase 80 = agua permanente, 50 = construido; GSW 'occurrence' en %). NO probado localmente."""
    import ee
    wc = ee.ImageCollection("ESA/WorldCover/v200").first().select("Map")
    gsw = ee.Image("JRC/GSW1_4/GlobalSurfaceWater").select("occurrence")
    mb = ee.Image(cfg["labels"]["collection_asset"]).select(cfg["labels"]["band"])
    return {
        "wc_agua": wc.eq(80), "gsw_agua_permanente": gsw.unmask(0).gte(90), "mb_agua_33": mb.eq(33),
        "wc_construido": wc.eq(50), "mb_urbano_24": mb.eq(24),
    }


def _imagen_celdas(cfg, umbrales_agua, umbrales_const, escala):
    """Imagen de bandas 0/1 (una por capa x umbral) sobre la grilla de celdas de 640 m (SR-ORG:6974, igual area)."""
    import ee
    capas = capas_binarias(cfg)
    proj = ee.Projection("SR-ORG:6974").atScale(escala)
    fr = {k: _fraccion_640(v, proj, escala) for k, v in capas.items()}
    umbr = {"wc_agua": umbrales_agua, "gsw_agua_permanente": umbrales_agua, "mb_agua_33": umbrales_agua,
            "wc_construido": umbrales_const, "mb_urbano_24": umbrales_const}
    bandas = {}
    for k, us in umbr.items():
        for u in us:
            bandas[f"{k}|{u}"] = fr[k].gte(u)
    for u in umbrales_const:      # acuerdo entre dos fuentes de construido
        bandas[f"wc_y_mb_construido|{u}"] = fr["wc_construido"].gte(u).And(fr["mb_urbano_24"].gte(u))
    bandas["wc_agua_parcial|0.2-0.6"] = fr["wc_agua"].gte(0.2).And(fr["wc_agua"].lt(0.6))   # cauces angostos / orillas
    nombres = list(bandas)
    celdas = ee.Image.cat([bandas[n].rename(_col(n)) for n in nombres]).toInt()
    return nombres, celdas, proj


def _col(nombre):
    return nombre.replace("|", "_").replace(".", "p").replace("-", "a")


def _bbox(geom_geojson):
    import ee
    b = ee.Geometry(geom_geojson, None, False).bounds().coordinates().getInfo()[0]
    return (min(p[0] for p in b), min(p[1] for p in b), max(p[0] for p in b), max(p[1] for p in b))


def contar_celdas_ee(geom_geojson, cfg, umbrales_agua=(0.2, 0.5, 0.9), umbrales_const=(0.3, 0.5, 0.7),
                     paso_tesela=2.0, escala=640, reintentos=3, log=print):
    """Numero de celdas de 640 m cuya fraccion de agua / construido alcanza cada umbral, por capa, en una region
    (teselada en grados para no exceder limites de EE). Devuelve (DataFrame, lista de errores)."""
    import ee
    from .ee_ops import con_reintentos
    nombres, celdas, _ = _imagen_celdas(cfg, umbrales_agua, umbrales_const, escala)
    region = ee.Geometry(geom_geojson, None, False)
    cols = celdas.bandNames().getInfo()
    tot = {c: 0 for c in cols}
    errores = []
    for (w, s, e, n) in teselas(_bbox(geom_geojson), paso_tesela):
        parte = region.intersection(ee.Geometry.Rectangle([w, s, e, n], None, False), 1)
        try:
            r = con_reintentos(lambda: celdas.reduceRegion(reducer=ee.Reducer.sum(), geometry=parte, crs="SR-ORG:6974",
                                                           scale=escala, maxPixels=int(1e11), tileScale=16).getInfo(),
                               intentos=reintentos)
            for c in cols:
                tot[c] += int(r.get(c) or 0)
        except Exception as ex:  # noqa: BLE001
            errores.append((round(w, 2), round(s, 2), "celdas", str(ex)[:120]))
        log(f"  tesela {w:.1f},{s:.1f},{e:.1f},{n:.1f} lista")
    filas = []
    for nom, col in zip(nombres, cols):
        capa, u = nom.split("|")
        filas.append({"capa": capa, "umbral_fraccion": u, "celdas_640m": tot[col]})
    return pd.DataFrame(filas), errores


def contar_bloques_ee(geom_geojson, cfg, umbrales_agua=(0.2, 0.5, 0.9), umbrales_const=(0.3, 0.5, 0.7),
                      paso_tesela=2.0, escala=640, celdas_por_bloque=16, reintentos=3, log=print):
    """Bloques de `celdas_por_bloque` x 640 m (= 10,24 km) con al menos una celda que cumple cada umbral: cota
    superior de parches separados >= 10 km. Asigna a cada celda un id de bloque (coordenadas de pixel // 16) y cuenta
    ids distintos con un histograma de frecuencias (no usa reduceResolution a 10 km, que excede el limite de
    reproyeccion). Los bloques en el borde de una tesela pueden contarse dos veces. NO probado localmente."""
    import ee
    from .ee_ops import con_reintentos
    nombres, celdas, proj = _imagen_celdas(cfg, umbrales_agua, umbrales_const, escala)
    cols = celdas.bandNames().getInfo()
    xy = ee.Image.pixelCoordinates(proj)
    ident = (xy.select("x").divide(celdas_por_bloque).floor().add(50000).multiply(100000)
             .add(xy.select("y").divide(celdas_por_bloque).floor().add(50000))).toDouble()
    ids = ee.Image.cat([ident.updateMask(celdas.select(c)).rename(c) for c in cols])
    region = ee.Geometry(geom_geojson, None, False)
    vistos = {c: set() for c in cols}
    errores = []
    for (w, s, e, n) in teselas(_bbox(geom_geojson), paso_tesela):
        parte = region.intersection(ee.Geometry.Rectangle([w, s, e, n], None, False), 1)
        try:
            r = con_reintentos(lambda: ids.reduceRegion(reducer=ee.Reducer.frequencyHistogram(), geometry=parte,
                                                        crs="SR-ORG:6974", scale=escala, maxPixels=int(1e11),
                                                        tileScale=16).getInfo(), intentos=reintentos)
            for c in cols:
                vistos[c].update((r.get(c) or {}).keys())
        except Exception as ex:  # noqa: BLE001
            errores.append((round(w, 2), round(s, 2), "bloques", str(ex)[:120]))
        log(f"  tesela {w:.1f},{s:.1f},{e:.1f},{n:.1f} lista")
    filas = []
    for nom, col in zip(nombres, cols):
        capa, u = nom.split("|")
        filas.append({"capa": capa, "umbral_fraccion": u, "bloques_10km": len(vistos[col])})
    return pd.DataFrame(filas), errores
