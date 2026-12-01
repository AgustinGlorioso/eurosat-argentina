"""Candidatos de agua para SeaLake a partir de OSM `natural=water` con `water=lagoon` (u otros valores) -- solo lectura/calculo.

Los candidatos SeaLake de v7 salen de `natural=water` + `water=lake|reservoir` (centro de la caja del poligono). Aqui se leen
tambien los poligonos con otro valor de `water` (p. ej. `lagoon`) desde el mismo extracto de Geofabrik (osmium export).

Como el punto de origen debe caer dentro del agua, el ancla es el POLO DE INACCESIBILIDAD del poligono (el punto mas
alejado de la orilla, `shapely.ops.polylabel`), no el centro de la caja. El radio del circulo inscrito (m) solo se usa como
prefiltro de eficiencia (una huella de 640 m con >= 90 % de agua exige un radio inscrito de ~300 m); el criterio real sigue
siendo la fraccion de agua WorldCover medida sobre la huella exacta (agua >= 0,90). No usa resultados de revision.
"""
import gzip
import json
from pathlib import Path

import numpy as np
import pandas as pd


def poligonos_agua_osm(ruta, bbox=None, log=print):
    """Lee un GeoJSON-seq (osmium export; .gz permitido) y devuelve un DataFrame con los poligonos `natural=water`:
    osm_id (id del feature, p. ej. 'w123'/'r45'; si no hay id, 'n<linea>'), water (valor de la etiqueta o ''), name, geom
    (shapely, lon/lat). `bbox` = (minlon, minlat, maxlon, maxlat) descarta lo que queda fuera. Geometrias invalidas se reparan."""
    import shapely
    from shapely.geometry import shape
    ruta = Path(ruta)
    abrir = (lambda: gzip.open(ruta, "rt", encoding="utf-8")) if ruta.suffix == ".gz" else (lambda: open(ruta, encoding="utf-8"))
    filas, n = [], 0
    with abrir() as f:
        for linea in f:
            linea = linea.strip().lstrip("\x1e")
            if not linea:
                continue
            n += 1
            feat = json.loads(linea)
            g, props = feat.get("geometry"), feat.get("properties") or {}
            if not g or g["type"] not in ("Polygon", "MultiPolygon") or props.get("natural") != "water":
                continue
            geom = shape(g)
            if not geom.is_valid:
                geom = shapely.make_valid(geom)
            if bbox is not None:
                a, b, c, d = geom.bounds
                if c < bbox[0] or a > bbox[2] or d < bbox[1] or b > bbox[3]:
                    continue
            filas.append({"osm_id": str(feat.get("id") or f"n{n}"), "water": props.get("water", ""), "name": props.get("name", ""), "geom": geom})
            if n % 100000 == 0:
                log(f"    {n} features leidos")
    return pd.DataFrame(filas, columns=["osm_id", "water", "name", "geom"])


def guardar_poligonos_agua(df, ruta):
    """Cache compacto (.geojsonseq.gz) de los poligonos de agua. No sobrescribe."""
    import shapely
    ruta = Path(ruta)
    if ruta.exists():
        raise FileExistsError(ruta)
    tmp = ruta.with_name(ruta.name + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        for r in df.itertuples():
            f.write(json.dumps({"type": "Feature", "id": r.osm_id, "properties": {"natural": "water", "water": r.water, "name": r.name},
                                "geometry": json.loads(shapely.to_geojson(shapely.set_precision(r.geom, 1e-6)))}) + "\n")
    tmp.replace(ruta)


def anclas_interiores(df, tolerancia_m=5.0, radio_min_m=0.0):
    """Una fila por poligono con: osm_id, water, name, longitude, latitude (polo de inaccesibilidad de la parte mas grande),
    radio_inscrito_m, ancho_m, alto_m (caja envolvente) y area_km2. Descarta radio_inscrito_m < radio_min_m."""
    from pyproj import Transformer
    from shapely.ops import polylabel, transform

    from .grid import utm_epsg
    filas = []
    for r in df.itertuples():
        g = r.geom
        c = g.centroid
        epsg = f"EPSG:{utm_epsg(c.x, c.y)}"
        directo = Transformer.from_crs("EPSG:4326", epsg, always_xy=True)
        gu = transform(directo.transform, g)
        parte = max(gu.geoms, key=lambda p: p.area) if gu.geom_type == "MultiPolygon" else gu
        if parte.is_empty or parte.area <= 0:
            continue
        polo = polylabel(parte, tolerance=tolerancia_m)
        radio = float(polo.distance(parte.boundary))
        if radio < radio_min_m:
            continue
        lo, la = Transformer.from_crs(epsg, "EPSG:4326", always_xy=True).transform(polo.x, polo.y)
        x0, y0, x1, y1 = gu.bounds
        filas.append({"osm_id": r.osm_id, "water": r.water, "name": r.name, "longitude": lo, "latitude": la,
                      "radio_inscrito_m": round(radio, 1), "ancho_m": round(x1 - x0, 1), "alto_m": round(y1 - y0, 1),
                      "area_km2": round(gu.area / 1e6, 4)})
    return pd.DataFrame(filas, columns=["osm_id", "water", "name", "longitude", "latitude", "radio_inscrito_m", "ancho_m", "alto_m", "area_km2"])
