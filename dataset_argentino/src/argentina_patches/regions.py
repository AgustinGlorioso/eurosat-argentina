"""Regiones de estudio: union de provincias del IGN, buffer interno y versionado."""
import json
from pathlib import Path

import numpy as np
import shapely
from pyproj import Geod, Transformer
from shapely.geometry import mapping, shape
from shapely.ops import unary_union
from shapely.prepared import prep

from .config import PROJECT_ROOT, sha256_file
from .grid import HALF_DIAG_M, patch_polygon_lonlat

MARGEN_SEGURIDAD_M = 20  # sobre la semidiagonal del parche


def leer_provincias(path):
    """Lee el FeatureCollection del IGN. Devuelve {codigo INDEC (in1): (nombre, geometria)}."""
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    out = {}
    for ft in d["features"]:
        p = ft["properties"]
        geom = shape(ft["geometry"])
        if not geom.is_valid:
            geom = shapely.make_valid(geom)
        out[p["in1"]] = (p["nam"], geom)
    return out


def proyector_local(geom):
    """Proyeccion azimutal equidistante centrada en la region (distancias en metros, error < 0.2 %)."""
    c = geom.centroid
    pj = f"+proj=aeqd +lat_0={c.y:.6f} +lon_0={c.x:.6f} +datum=WGS84 +units=m"
    ida = Transformer.from_crs("EPSG:4326", pj, always_xy=True)
    vuelta = Transformer.from_crs(pj, "EPSG:4326", always_xy=True)
    def _aplicar(t):
        return lambda g: shapely.transform(g, lambda c: np.column_stack(t.transform(c[:, 0], c[:, 1])))
    return _aplicar(ida), _aplicar(vuelta)


def construir_region(item, regions_cfg, raiz=PROJECT_ROOT):
    """Construye una region a partir de su definicion en project.yaml."""
    archivos = item.get("raw_files") or [item["raw_file"]]
    rutas = [raiz / regions_cfg["raw_dir"] / a for a in archivos]
    provs = {}
    for ruta in rutas:
        for cod, v in leer_provincias(ruta).items():
            if cod in provs:
                raise ValueError(f"{item['id']}: provincia {cod} repetida en {ruta.name}")
            provs[cod] = v
    faltan = [c for c in item["province_codes"] if c not in provs]
    if faltan:
        raise ValueError(f"{item['id']}: provincias {faltan} no estan en {archivos}")
    sobran = sorted(set(provs) - set(item["province_codes"]))
    if sobran:
        raise ValueError(f"{item['id']}: el archivo trae provincias no declaradas {sobran}")

    region = unary_union([provs[c][1] for c in item["province_codes"]])
    ida, vuelta = proyector_local(region)
    buf, tol = regions_cfg["inner_buffer_m"], regions_cfg["simplify_tolerance_m"]
    if buf - tol < HALF_DIAG_M + MARGEN_SEGURIDAD_M:
        raise ValueError(f"buffer {buf} - tolerancia {tol} no garantiza {HALF_DIAG_M:.1f} m de margen")

    region_m = ida(region)
    muestreo_m = region_m.buffer(-buf).simplify(tol, preserve_topology=True)
    if muestreo_m.is_empty:
        raise ValueError(f"{item['id']}: el buffer interno vacia la region")
    # margen real, medido (no solo teorico)
    margen = float(muestreo_m.distance(region_m.boundary))
    if margen < HALF_DIAG_M + MARGEN_SEGURIDAD_M:
        raise ValueError(f"{item['id']}: margen medido {margen:.1f} m insuficiente")
    muestreo = shapely.set_precision(vuelta(muestreo_m), 1e-6)

    geod = Geod(ellps="WGS84")
    return {
        "id": item["id"],
        "raw_files": {r.name: sha256_file(r) for r in rutas},
        "provinces": {c: provs[c][0] for c in item["province_codes"]},
        "pending_provinces": item.get("pending_provinces", []),
        "area_km2": round(abs(geod.geometry_area_perimeter(region)[0]) / 1e6, 1),
        "sum_province_area_km2": round(sum(abs(geod.geometry_area_perimeter(g)[0]) for _, g in provs.values()) / 1e6, 1),
        "sampling_area_km2": round(abs(geod.geometry_area_perimeter(muestreo)[0]) / 1e6, 1),
        "vertices_region": int(shapely.get_num_coordinates(region)),
        "vertices_sampling": int(shapely.get_num_coordinates(muestreo)),
        "measured_margin_m": round(margen, 1),
        "geom_region": region,
        "geom_sampling": muestreo,
        "geoms_provinces": {c: provs[c][1] for c in item["province_codes"]},
    }


class RegionSet:
    """Acceso en memoria a las regiones (geometria completa) para QC y asignacion de provincia."""

    def __init__(self, regiones):
        self.regiones = {r["id"]: r for r in regiones}
        self._prep = {k: prep(r["geom_region"]) for k, r in self.regiones.items()}

    def patch_inside(self, region_id, lon, lat, crs=None):
        """QC #3: la huella exacta del parche esta cubierta por la region (geometria sin simplificar)."""
        huella = shapely.Polygon(patch_polygon_lonlat(lon, lat, crs))
        return self._prep[region_id].covers(huella)

    def province_of(self, region_id, lon, lat):
        pt = shapely.Point(lon, lat)
        for cod, g in self.regiones[region_id]["geoms_provinces"].items():
            if g.covers(pt):
                return cod, self.regiones[region_id]["provinces"][cod]
        return None, None


def escribir_salidas(regiones, regions_cfg, version, raiz=PROJECT_ROOT):
    """Escribe un GeoJSON de muestreo por region y el manifiesto de la version. No sobrescribe."""
    out = raiz / regions_cfg["out_dir"]
    out.mkdir(parents=True, exist_ok=True)
    manifiesto = {"version": version, "crs": regions_cfg["crs"],
                  "inner_buffer_m": regions_cfg["inner_buffer_m"],
                  "simplify_tolerance_m": regions_cfg["simplify_tolerance_m"],
                  "patch_half_diagonal_m": round(HALF_DIAG_M, 2), "regions": {}}
    for r in regiones:
        ruta = out / f"{r['id']}_sampling.geojson"
        fc = {"type": "FeatureCollection", "features": [{
            "type": "Feature",
            "properties": {"region_id": r["id"], "version": version, "role": "sampling_polygon"},
            "geometry": mapping(r["geom_sampling"])}]}
        _escribir_idempotente(ruta, json.dumps(fc, separators=(",", ":")))
        meta = {k: v for k, v in r.items() if not k.startswith("geom")}
        meta["sampling_file"] = ruta.name
        meta["sampling_sha256"] = sha256_file(ruta)
        manifiesto["regions"][r["id"]] = meta
    ruta_m = out / f"{version}.json"
    _escribir_idempotente(ruta_m, json.dumps(manifiesto, indent=2, ensure_ascii=False))
    return ruta_m


def _escribir_idempotente(ruta, texto):
    """Escribe si no existe; si existe con contenido identico no hace nada; si difiere, falla."""
    datos = texto.encode("utf-8")
    if ruta.exists():
        if ruta.read_bytes() != datos:
            raise FileExistsError(f"{ruta} ya existe con otro contenido; allow_overwrite es false")
        return
    ruta.write_bytes(datos)
