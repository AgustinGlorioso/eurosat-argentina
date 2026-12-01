"""Re-anclaje del parche sobre la geometria real de OSM (propuesta D, docs/PROPUESTA_D_REANCLADO_INDUSTRIAL.md).

El punto de origen de un candidato OSM es el centro de la caja envolvente del poligono; en poligonos alargados o con forma
de L puede caer fuera de la parte de la categoria. Aqui se busca, dentro de +-max_shift_m y en pasos de step_m, el centro que
maximiza la cobertura de la UNION de poligonos de la categoria en la huella 64x64 (a 10 m, alineada a la grilla de
`patch_grid`). La medida es por pixel (centro del pixel dentro de algun poligono). No usa resultados de revision ni del modelo.
"""
import gzip
import json
from pathlib import Path

import numpy as np

from .grid import PATCH_PX, RES_M, utm_epsg

CATEGORIAS = {"industrial": "landuse_industrial", "residential": "landuse_residential"}


# ------------------------------------------------------------------ carga de poligonos
def cargar_poligonos(ruta_geojsonseq, bbox=None, log=print):
    """Lee un GeoJSON-seq (osmium export) o un .gz del mismo y devuelve {'industrial': [geom], 'residential': [geom]} (shapely,
    lon/lat). `bbox` = (minlon, minlat, maxlon, maxlat) descarta lo que queda fuera. Geometrias invalidas se reparan."""
    import shapely
    from shapely.geometry import shape

    from .candidatos_osm import categoria_de_feature
    inv = {v: k for k, v in CATEGORIAS.items()}
    ruta = Path(ruta_geojsonseq)
    abrir = (lambda: gzip.open(ruta, "rt", encoding="utf-8")) if ruta.suffix == ".gz" else (lambda: open(ruta, encoding="utf-8"))
    out = {k: [] for k in CATEGORIAS}
    n = 0
    with abrir() as f:
        for linea in f:
            linea = linea.strip().lstrip("\x1e")
            if not linea:
                continue
            n += 1
            feat = json.loads(linea)
            g = feat.get("geometry")
            if not g or g["type"] not in ("Polygon", "MultiPolygon"):
                continue
            cat = categoria_de_feature(feat.get("properties") or {}, g["type"])
            if cat not in inv:
                continue
            geom = shape(g)
            if not geom.is_valid:
                geom = shapely.make_valid(geom)
            if bbox is not None:
                a, b, c, d = geom.bounds
                if c < bbox[0] or a > bbox[2] or d < bbox[1] or b > bbox[3]:
                    continue
            out[inv[cat]].append(geom)
            if n % 100000 == 0:
                log(f"    {n} features leidos")
    return out


def guardar_poligonos(poligonos, ruta):
    """Cache compacto (.geojsonseq.gz, coordenadas a 6 decimales) con la propiedad landuse. No sobrescribe."""
    import shapely
    ruta = Path(ruta)
    if ruta.exists():
        raise FileExistsError(ruta)
    tmp = ruta.with_name(ruta.name + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        for clave, geoms in poligonos.items():
            for g in geoms:
                f.write(json.dumps({"type": "Feature", "properties": {"landuse": clave},
                                    "geometry": json.loads(shapely.to_geojson(shapely.set_precision(g, 1e-6)))}) + "\n")
    tmp.replace(ruta)


def cargar_cache(ruta):
    """Inverso de guardar_poligonos: {'industrial': [...], 'residential': [...]}."""
    from shapely.geometry import shape
    out = {k: [] for k in CATEGORIAS}
    with gzip.open(ruta, "rt", encoding="utf-8") as f:
        for linea in f:
            if linea.strip():
                feat = json.loads(linea)
                out[feat["properties"]["landuse"]].append(shape(feat["geometry"]))
    return out


class IndiceCategoria:
    """Poligonos de una categoria con indice espacial (STRtree) para consultas por ventana."""

    def __init__(self, geoms):
        from shapely import STRtree
        self.geoms = list(geoms)
        self.arbol = STRtree(self.geoms) if self.geoms else None

    def en_ventana(self, minlon, minlat, maxlon, maxlat):
        from shapely.geometry import box
        if self.arbol is None:
            return []
        idx = self.arbol.query(box(minlon, minlat, maxlon, maxlat))
        return [self.geoms[i] for i in idx]


# ------------------------------------------------------------------ nucleo
def _a_utm(geoms, transformador):
    from shapely.ops import transform
    return [transform(transformador.transform, g) for g in geoms]


def mascara_categoria(indice, lon, lat, semi_m, crs=None):
    """Rasteriza (10 m) la union de poligonos de la categoria en una ventana cuadrada de lado 2*semi_m centrada en el punto
    (ajustado a la grilla de 10 m como patch_grid). Devuelve (mascara bool [n, n], x0, y0 esquina sup. izq. UTM, crs)."""
    from pyproj import Transformer
    from rasterio import features
    from rasterio.transform import from_origin
    crs = crs or f"EPSG:{utm_epsg(lon, lat)}"
    directo = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    x, y = directo.transform(lon, lat)
    cx, cy = round(x / RES_M) * RES_M, round(y / RES_M) * RES_M
    n = int(round(2 * semi_m / RES_M))
    x0, y0 = cx - n * RES_M / 2, cy + n * RES_M / 2
    inverso = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    lo0, la0 = inverso.transform(x0 - 50, y0 + 50)
    lo1, la1 = inverso.transform(x0 + n * RES_M + 50, y0 - n * RES_M - 50)
    geoms = indice.en_ventana(min(lo0, lo1), min(la0, la1), max(lo0, lo1), max(la0, la1)) if indice is not None else []
    if not geoms:
        return np.zeros((n, n), bool), x0, y0, crs
    geoms = _a_utm(geoms, directo)
    m = features.rasterize([(g, 1) for g in geoms if not g.is_empty], out_shape=(n, n), transform=from_origin(x0, y0, RES_M, RES_M),
                           fill=0, dtype="uint8", all_touched=False)
    return m.astype(bool), x0, y0, crs


def reanclar(indice_ind, lon, lat, max_shift_m=320, step_m=40, indice_res=None, crs=None):
    """Mejor centro dentro de +-max_shift_m. Devuelve dict con: lon, lat (centro efectivo), shift_m, dx_m (este), dy_m (norte),
    cover_original, cover_nuevo, cover_residential (en el centro nuevo; None sin indice_res).
    Empate -> menor desplazamiento; luego orden fijo (dy, dx) para ser determinista."""
    from pyproj import Transformer
    semi = PATCH_PX * RES_M / 2 + max_shift_m
    m, x0, y0, crs = mascara_categoria(indice_ind, lon, lat, semi, crs)
    n, p = m.shape[0], PATCH_PX
    paso = int(round(step_m / RES_M))
    tope = int(round(max_shift_m / RES_M))
    ii = np.pad(m.astype(np.int64).cumsum(0).cumsum(1), ((1, 0), (1, 0)))      # imagen integral
    ctr = (n - p) // 2                                                           # esquina sup. izq. de la huella sin desplazar

    def cobertura(r, c):
        return (ii[r + p, c + p] - ii[r, c + p] - ii[r + p, c] + ii[r, c]) / (p * p)

    cand = []
    for dr in range(-tope, tope + 1, paso):
        for dc in range(-tope, tope + 1, paso):
            cand.append((-cobertura(ctr + dr, ctr + dc), dr * dr + dc * dc, dr, dc))
    _, _, dr, dc = min(cand)
    cx0, cy0 = x0 + n * RES_M / 2, y0 - n * RES_M / 2
    nx, ny = cx0 + dc * RES_M, cy0 - dr * RES_M
    lo, la = Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform(nx, ny)
    res = None
    if indice_res is not None:
        mr, *_ = mascara_categoria(indice_res, lo, la, PATCH_PX * RES_M / 2, crs)
        res = float(mr.mean())
    return {"lon": lo, "lat": la, "shift_m": float(np.hypot(dr, dc) * RES_M), "dx_m": float(dc * RES_M), "dy_m": float(-dr * RES_M),
            "cover_original": float(cobertura(ctr, ctr)), "cover_nuevo": float(cobertura(ctr + dr, ctr + dc)), "cover_residential": res}
