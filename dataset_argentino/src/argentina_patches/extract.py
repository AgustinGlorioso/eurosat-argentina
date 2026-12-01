"""Extraccion de parches con compuerta de confirmacion. La descarga real se inyecta (ee_ops.descargar_parche).

Con confirmar=False no se llama a Earth Engine ni se escribe ningun archivo: solo se devuelve el plan."""
import datetime
import inspect
import json
import logging
import os
from pathlib import Path

import pandas as pd

from . import PIPELINE_VERSION
from .config import sha256_file
from .grid import patch_grid
from .manifest import log_event
from .labels import evaluar_etiqueta
from .qc import revisar_array_s2, revisar_tif

for _n in ("rasterio._env", "rasterio._err", "rasterio"):
    logging.getLogger(_n).setLevel(logging.CRITICAL)  # aviso inocuo de GDAL con los GeoTIFF de EE

BYTES_POR_PARCHE_APROX = 13 * 64 * 64 * 2 + 64 * 64 + 4000  # S2 uint16 + etiquetas uint8 + cabeceras


def rutas_parche(raw_dir, fila):
    d = Path(raw_dir) / fila["region_id"] / fila["class_name"]
    return d / f"{fila['patch_id']}.tif", d / f"{fila['patch_id']}_mb.tif"


def _es_reserva(serie):
    return serie.astype(str).str.lower().eq("true")


def plan_descarga(man, raw_dir, rank_max, incluir_reserva=False, clases=None, rank_min=None):
    """Que se descargaria: parches 'selected' con rank_min <= rank <= rank_max (y de las `clases` indicadas, si se
    indican). No toca nada."""
    df = man.df[man.df.status == "selected"].copy()
    rank = pd.to_numeric(df.selection_rank, errors="coerce")
    df = df[rank <= rank_max]
    if rank_min is not None:
        df = df[pd.to_numeric(df.selection_rank, errors="coerce") >= rank_min]
    if clases:
        df = df[df.class_name.isin(list(clases))]
    if not incluir_reserva:
        df = df[~_es_reserva(df.is_reserve)]
    filas = []
    for _, r in df.sort_values(["region_id", "class_name", "selection_rank"]).iterrows():
        s2, mb = rutas_parche(raw_dir, r)
        filas.append({"patch_id": r.patch_id, "region": r.region_id, "clase": r.class_name,
                      "provincia": r.province_name, "rank": int(r.selection_rank), "estacion": r.season,
                      "fecha": r.acquisition_date, "escena": r.sentinel2_image_id,
                      "archivo_s2": str(s2), "accion": "adoptar_si_valido" if s2.exists() and mb.exists() else "descargar"})
    return pd.DataFrame(filas, columns=["patch_id", "region", "clase", "provincia", "rank", "estacion", "fecha",
                                        "escena", "archivo_s2", "accion"])


def resumen_plan(plan):
    n = int((plan.accion == "descargar").sum()) if len(plan) else 0
    return {"parches": len(plan), "a_descargar": n, "ya_en_disco": len(plan) - n,
            "tamano_aprox_MB": round(n * BYTES_POR_PARCHE_APROX / 1e6, 1),
            "llamadas_ee_aprox": n * 3}  # CRS de la escena + 2 computePixels


def _llamar_descarga(fn, lon, lat, s2_id, class_name):
    """descargar_fn(lon, lat, s2_id) como hasta ahora; si acepta `class_name` (o **kwargs) se le pasa, porque la imagen
    de etiquetas depende de la clase (MapBiomas o WorldCover)."""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        params = {}
    if "class_name" in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return fn(lon, lat, s2_id, class_name=class_name)
    return fn(lon, lat, s2_id)


def _escribir_atomico(path, datos):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(datos)
    os.replace(tmp, path)


def _apartar(path, marca):
    """Renombra (no borra) un archivo sospechoso."""
    if path.exists():
        os.replace(path, path.with_name(f"{path.name}.bad_{marca}"))


def _validar_y_leer(s2p, mbp, grid):
    """Chequeo estructural minimo (CLAUDE.md, QC 1-3): bandas, tamano, transform, CRS."""
    import rasterio
    problemas = revisar_tif(s2p, grid, 13) + [f"mb:{p}" for p in revisar_tif(mbp, grid, 1)]
    if problemas:
        return problemas, None, None
    with rasterio.open(s2p) as src:
        s2, tf = src.read(), src.transform
    with rasterio.open(mbp) as src:
        mb = src.read(1)
    return [], (s2, mb), tf


def extraer(man, cfg, config_hash, descargar_fn, raw_dir, raiz, log_path=None, rank_max=None, confirmar=False,
            incluir_reserva=False, reintentar_errores=False, clases=None, rank_min=None):
    """Descarga los parches del plan. Idempotente y reanudable: tras cada parche se guarda el manifiesto.

    descargar_fn(lon, lat, s2_id[, class_name]) -> (grid, crs, bytes_s2, bytes_mb). Todo parche descargado pasa a
    'needs_review'; los avisos de calidad quedan en qc_flags para el revisor (no se rechaza automaticamente).
    Un GeoTIFF estructuralmente invalido se aparta (.bad_*) y el parche queda en 'error'."""
    rank_max = rank_max or cfg["extraction"]["pilot_rank_max"]
    if reintentar_errores and confirmar:
        err = man.df[man.df.status == "error"]
        if clases:
            err = err[err.class_name.isin(list(clases))]
        for pid in err.patch_id:
            man.upsert(pid, status="selected")
    plan = plan_descarga(man, raw_dir, rank_max, incluir_reserva, clases, rank_min)
    if not confirmar:
        return plan.assign(resultado="NO ejecutado (confirmar=False)")
    max_inv = cfg["imagery"]["pixel_cloud_shadow_mask"]["max_invalid_fraction"]
    marca = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    resultados = []
    for _, p in plan.iterrows():
        pid = p.patch_id
        r = man.row(pid)
        s2p, mbp = rutas_parche(raw_dir, r)
        previos = 0 if pd.isna(r["attempts"]) else int(r["attempts"])
        man.upsert(pid, attempts=previos + 1)
        try:
            adoptado = False
            if s2p.exists() and mbp.exists():  # archivo previo: se adopta si es valido, si no se aparta
                import rasterio
                with rasterio.open(s2p) as src:
                    crs_previo = src.crs.to_string() if src.crs else None
                grid, _, crs = patch_grid(r["longitude"], r["latitude"], crs_previo) if crs_previo else (None, None, None)
                problemas, datos, tf = _validar_y_leer(s2p, mbp, grid) if grid else (["sin_crs"], None, None)
                if problemas:
                    _apartar(s2p, marca), _apartar(mbp, marca)
                else:
                    adoptado = True
            if not adoptado:
                grid, crs, b_s2, b_mb = _llamar_descarga(descargar_fn, r["longitude"], r["latitude"],
                                                         r["sentinel2_image_id"], r["class_name"])
                _escribir_atomico(s2p, b_s2)
                _escribir_atomico(mbp, b_mb)
                problemas, datos, tf = _validar_y_leer(s2p, mbp, grid)
                if problemas:
                    _apartar(s2p, marca), _apartar(mbp, marca)
                    raise ValueError("tif_invalido: " + "; ".join(problemas))
            s2, mb = datos
            lab, flags = evaluar_etiqueta(cfg, r["class_name"], mb), revisar_array_s2(s2)   # MapBiomas o WorldCover
            avisos = []
            if flags["frac_sin_dato"] > max_inv:
                avisos.append("sin_dato")
            if flags["bandas_planas"]:
                avisos.append("bandas_planas")
            if not lab["cumple"]:
                avisos.append(lab["motivo"])      # fraccion_clase_bajo_umbral (MapBiomas) | criterio_no_cumplido (WorldCover)
            man.upsert(pid, status="downloaded", crs=crs, transform=json.dumps([round(v, 6) for v in tf[:6]]),
                       width=s2.shape[2], height=s2.shape[1],
                       raw_path=os.path.relpath(s2p, raiz).replace("\\", "/"),
                       label_raster_path=os.path.relpath(mbp, raiz).replace("\\", "/"),
                       sha256_s2=sha256_file(s2p), sha256_label=sha256_file(mbp),
                       class_fraction=lab["class_fraction"], dominant_code=lab["dominant_code"],
                       code_fractions=json.dumps({k: round(v, 4) for k, v in sorted(lab["code_fractions"].items())}),
                       qc_flags=json.dumps({"avisos": avisos, "frac_sin_dato": round(flags["frac_sin_dato"], 4),
                                            "frac_saturado": round(flags["frac_saturado"], 4),
                                            "etiqueta": {k: round(v, 4) for k, v in lab["fracciones"].items()}}),
                       error_message=None, pipeline_version=PIPELINE_VERSION, config_version=config_hash)
            man.upsert(pid, status="needs_review")
            res = "adoptado" if adoptado else "descargado"
        except Exception as e:  # un parche con error no frena el lote
            man.upsert(pid, status="error", error_message=f"{type(e).__name__}: {str(e)[:200]}")
            res = "error"
        man.save()
        if log_path:
            log_event(log_path, evento=f"extraccion_{res}", patch_id=pid)
        resultados.append((pid, res))
    return plan.merge(pd.DataFrame(resultados, columns=["patch_id", "resultado"]), on="patch_id", how="left")
