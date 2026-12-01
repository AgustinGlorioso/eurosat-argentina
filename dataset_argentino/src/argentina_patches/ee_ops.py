"""Operaciones con Earth Engine. NO PROBADO localmente: requiere ee y credenciales (Colab).

Cada funcion hace pocas llamadas al servidor y reintenta errores transitorios. Nada aqui descarga
imagenes: solo consulta (busqueda de candidatos, fracciones de clase y escenas disponibles)."""
import json
import time

import numpy as np
import pandas as pd

from .grid import patch_polygon_lonlat

PATCH_M = 640
ESCALA_MB = 30
_TRANSITORIOS = ("too many requests", "429", "503", "500", "internal error", "timed out", "timeout",
                 "backend error", "deadline", "connection")


def con_reintentos(fn, intentos=4, espera=2.0):
    for k in range(intentos):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001  ee lanza varios tipos
            if k == intentos - 1 or not any(t in str(e).lower() for t in _TRANSITORIOS):
                raise
            time.sleep(espera ** (k + 1))


def iniciar(project):
    import ee
    try:
        ee.Initialize(project=project)
    except Exception:  # sin credenciales: pedirlas una vez, sin imprimir nada sensible
        ee.Authenticate()
        ee.Initialize(project=project)
    return ee


def imagen_etiquetas(cfg):
    import ee
    return ee.Image(cfg["labels"]["collection_asset"]).select(cfg["labels"]["band"])


def imagen_etiquetas_clase(cfg, class_name):
    """Imagen de etiquetas de una clase: MapBiomas para las 5 clases originales; ESA WorldCover v200 (banda Map, uint8
    con codigos 10-100) para las clases OSM + WorldCover. descargar_parche la remuestrea con nearest. NO probado
    fuera de Colab."""
    import ee
    from .labels import es_worldcover
    if es_worldcover(cfg["labels"]["classes"][class_name]):
        wc = cfg["labels"]["worldcover"]
        return ee.ImageCollection(wc["asset"]).first().select(wc["band"])
    return imagen_etiquetas(cfg)


def geometria_geojson(ruta_geojson):
    """Poligono de muestreo como ee.Geometry plano (no geodesico)."""
    import ee
    with open(ruta_geojson, encoding="utf-8") as f:
        g = json.load(f)["features"][0]["geometry"]
    return ee.Geometry(g, None, False)


def buscar_candidatos(lulc, codigos, geom, umbral, n_candidatos, seed):
    """Etapa 1: puntos al azar dentro de `geom` cuyas celdas de ~640 m tienen fraccion >= umbral.
    Es un prefiltro: la fraccion real se mide despues sobre la huella exacta (medir_huellas)."""
    import ee
    mascara = lulc.remap(codigos, [1] * len(codigos), 0).unmask(0).rename("clase")
    proj = lulc.projection().atScale(PATCH_M)
    frac = mascara.reduceResolution(reducer=ee.Reducer.mean(), maxPixels=1024).reproject(proj).rename("frac")
    ok = frac.gte(umbral).selfMask().rename("ok")
    muestra = ok.addBands(frac).stratifiedSample(
        numPoints=0, classBand="ok", classValues=[1], classPoints=[n_candidatos], region=geom,
        scale=PATCH_M, projection=proj, seed=seed, geometries=True, tileScale=4)
    feats = con_reintentos(lambda: muestra.getInfo())["features"]
    filas = [{"longitude": f["geometry"]["coordinates"][0], "latitude": f["geometry"]["coordinates"][1],
              "frac_prefiltro": f["properties"].get("frac")} for f in feats]
    return pd.DataFrame(filas, columns=["longitude", "latitude", "frac_prefiltro"])


def medir_huellas(lulc, df, codigos, lote=200):
    """Histograma de codigos MapBiomas sobre la huella 64x64 exacta de cada candidato (reduceRegions).
    Sin dato = codigo 0 (cuenta como 'no clase'). La fraccion se divide por el total del histograma
    (qc.fracciones_desde_histograma). Devuelve df + class_fraction, dominant_code, code_fractions."""
    import ee
    from .qc import fracciones_desde_histograma
    proj = lulc.projection()
    lulc = lulc.unmask(0)
    out = {}
    for ini in range(0, len(df), lote):
        trozo = df.iloc[ini:ini + lote]
        fc = ee.FeatureCollection([
            ee.Feature(ee.Geometry.Polygon([patch_polygon_lonlat(lo, la)], None, False), {"i": int(i)})
            for i, lo, la in zip(trozo.index, trozo.longitude, trozo.latitude)])
        red = lulc.reduceRegions(collection=fc, reducer=ee.Reducer.frequencyHistogram(),
                                 scale=ESCALA_MB, crs=proj, tileScale=4)
        for f in con_reintentos(lambda: red.getInfo())["features"]:
            out[f["properties"]["i"]] = f["properties"].get("histogram") or {}
    cf, dom, cfrac = [], [], []
    for i in df.index:
        r = fracciones_desde_histograma(out.get(int(i), {}), codigos)
        cf.append(r["class_fraction"])
        dom.append(np.nan if r["dominant_code"] is None else r["dominant_code"])
        cfrac.append(json.dumps({k: round(v, 4) for k, v in r["code_fractions"].items()}))
    df = df.copy()
    df["class_fraction"], df["dominant_code"], df["code_fractions"] = cf, dom, cfrac
    return df


def descargar_parche(lon, lat, s2_id, cfg, lulc):
    """Descarga un parche: 13 bandas Sentinel-2 (uint16) y raster de etiquetas MapBiomas (uint8), misma grilla.

    - Grilla 64x64 a 10 m en el CRS NATIVO de la escena (evita un remuestreo extra de las bandas de 10 m).
    - Bandas: resample bicubic (las de 20/60 m se llevan a 10 m); bicubic puede dar valores negativos:
      se recortan a 0 y se redondean antes de pasar a uint16.
    - Etiquetas: remuestreo nearest (default de EE); sin dato = 0, que no es un codigo de la leyenda.
    Devuelve (grid, crs, bytes_s2, bytes_mb). NO PROBADO fuera de Colab."""
    import ee
    im = cfg["imagery"]
    img = ee.Image(f"{im['collection']}/{s2_id}")
    crs = con_reintentos(lambda: img.select("B2").projection().crs().getInfo(), cfg["extraction"]["retries"])
    from .grid import patch_grid
    grid, _, crs = patch_grid(lon, lat, crs)
    s2 = (img.select(im["bands_eurosat_ms_order"]).resample(im["resampling_bands"])
          .max(0).round().toUint16())
    mb = lulc.unmask(0).toUint8()
    pedir = lambda imagen: ee.data.computePixels({"expression": imagen, "fileFormat": "GEO_TIFF", "grid": grid})  # noqa: E731
    return (grid, crs, con_reintentos(lambda: pedir(s2), cfg["extraction"]["retries"]),
            con_reintentos(lambda: pedir(mb), cfg["extraction"]["retries"]))


def opciones_escena(lon, lat, cfg, con_ndvi=False):
    """Escenas candidatas del ano que cubren la huella del parche, con su fraccion de pixeles validos.

    valid = fraccion de la huella (a 10 m) con cs_cdf >= min_clear_score; fuera de la escena cuenta
    como invalido (unmask(0)). Devuelve lista de {s2_id, time, cloudy, valid, covers}. Con con_ndvi=True agrega `ndvi` = NDVI medio de la huella
    ((B8-B4)/(B8+B4), sin mascara de nubes: usar junto con `valid`); sirve para elegir a mano una fecha sin vegetacion
    flotante en un cuerpo de agua. NO probado con Earth Engine real."""
    import ee
    im, m = cfg["imagery"], cfg["imagery"]["pixel_cloud_shadow_mask"]
    rect = ee.Geometry.Polygon([patch_polygon_lonlat(lon, lat)], None, False)
    s2 = (ee.ImageCollection(im["collection"]).filterBounds(rect)
          .filterDate(im["start_date"], im["end_date_exclusive"])
          .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", im["max_scene_cloud_percent"])))
    s2 = s2.linkCollection(ee.ImageCollection(m["asset"]), [m["band"]])

    def f(img):
        valido = (img.select(m["band"]).unmask(0).gte(m["min_clear_score"])
                  .reduceRegion(ee.Reducer.mean(), rect, 10, maxPixels=1e6).get(m["band"]))
        props = {"s2_id": img.get("system:index"), "time": img.get("system:time_start"),
                 "cloudy": img.get("CLOUDY_PIXEL_PERCENTAGE"), "valid": valido,
                 "covers": img.geometry().contains(rect, ee.ErrorMargin(1))}
        if con_ndvi:
            props["ndvi"] = (img.normalizedDifference(["B8", "B4"]).reduceRegion(ee.Reducer.mean(), rect, 10, maxPixels=1e6)
                             .get("nd"))
        return ee.Feature(None, props)

    filas = con_reintentos(lambda: ee.FeatureCollection(s2.map(f)).getInfo())["features"]
    return [{**x["properties"], "valid": x["properties"].get("valid") or 0.0} for x in filas]
