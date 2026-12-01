"""Diagnosticos de solo lectura sobre las salidas del dry-run y del piloto."""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import shapely

from .regions import proyector_local


def diagnostico_opciones_escena(scene_options_dir):
    """Resume las escenas candidatas guardadas: cuantas hay por parche y como se distribuye `valid`."""
    filas = []
    for f in Path(scene_options_dir).glob("*.json"):
        for o in json.loads(f.read_text(encoding="utf-8")):
            filas.append({"archivo": f.stem, **o})
    op = pd.DataFrame(filas)
    if op.empty:
        return {"opciones": 0}
    por_parche = op.groupby("archivo").size()
    return {"opciones": len(op), "por_parche_min_med_max": [int(por_parche.min()), float(por_parche.median()),
                                                            int(por_parche.max())],
            "valid_media": round(float(op.valid.mean()), 3), "valid_p25": round(float(op.valid.quantile(.25)), 3),
            "frac_valid_ge_0.99": round(float((op.valid >= 0.99).mean()), 3),
            "cubren_parche": round(float(op.covers.mean()), 3),
            "corr_nubes_valid": round(float(np.corrcoef(op.cloudy, op.valid)[0, 1]), 2)}


def concentracion_escenas(man_df):
    """Escenas distintas por combinacion, escenas repetidas y reparto mensual de los parches seleccionados."""
    sc = man_df[man_df.status == "selected"]
    por_combo = sc.groupby(["region_id", "class_name"]).sentinel2_image_id.agg(["nunique", "size"])
    return {"por_combinacion": por_combo,
            "escenas_repetidas": sc.sentinel2_image_id.value_counts().loc[lambda s: s > 1].to_dict(),
            "por_mes": sc.acquisition_date.str[:7].value_counts().sort_index().to_dict()}


def sesgo_borde(regiones, candidatos, seleccion):
    """Mediana de km al borde de la region: candidatos que pasan vs parches seleccionados (principales).

    candidatos / seleccion: {(region_id, clase): DataFrame}. Detecta si la seleccion se arrastra a la periferia."""
    filas = []
    for r in regiones:
        ida, _ = proyector_local(r["geom_region"])
        borde = ida(r["geom_region"]).boundary
        km = lambda d: np.array([borde.distance(ida(shapely.Point(lo, la))) / 1000  # noqa: E731
                                 for lo, la in zip(d.longitude, d.latitude)])
        for (rid, clase), sel in seleccion.items():
            if rid != r["id"]:
                continue
            c = candidatos[(rid, clase)]
            c = c[c.passes]
            p = sel[~sel.is_reserve.astype(bool)] if "is_reserve" in sel else sel
            filas.append({"region": rid, "clase": clase, "km_borde_candidatos": round(float(np.median(km(c))), 1),
                          "km_borde_seleccion": round(float(np.median(km(p))), 1)})
    return pd.DataFrame(filas)


def cercanos_a_existentes(nuevos, existentes, radio_km=1.0):
    """Pares (parche nuevo, parche existente de OTRA clase) con centros a menos de `radio_km`. Informativo: una huella
    de 640 m tiene semidiagonal 0,45 km, asi que < 0,9 km implica solapamiento posible. No excluye nada."""
    from .selection import haversine_km
    filas = []
    if len(nuevos) == 0 or len(existentes) == 0:
        return pd.DataFrame(columns=["patch_id", "class_name", "otro_patch_id", "otra_clase", "km"])
    for r in nuevos.itertuples():
        d = haversine_km(r.latitude, r.longitude, existentes.latitude.to_numpy(float), existentes.longitude.to_numpy(float))
        for i in np.where((d < radio_km) & (existentes.class_name.to_numpy() != r.class_name))[0]:
            filas.append({"patch_id": r.patch_id, "class_name": r.class_name, "otro_patch_id": existentes.patch_id.iloc[i],
                          "otra_clase": existentes.class_name.iloc[i], "km": round(float(d[i]), 3)})
    return pd.DataFrame(filas, columns=["patch_id", "class_name", "otro_patch_id", "otra_clase", "km"])


def _desplazamientos_m(lon0, lat0, lon, lat):
    dx = (np.asarray(lon, float) - lon0) * 111320.0 * np.cos(np.radians(lat0))
    dy = (np.asarray(lat, float) - lat0) * 110574.0
    return dx, dy


def huellas_solapadas(df, lado_m=640.0):
    """Pares de parches cuyas huellas cuadradas de `lado_m` se solapan (|dx| < lado y |dy| < lado, aproximacion con la
    huella alineada a norte-este). df: patch_id, class_name, longitude, latitude. Devuelve patch_id, otro_patch_id,
    clase, otra_clase, dx_m, dy_m y solape_pct (area compartida / area de la huella)."""
    d = df.reset_index(drop=True)
    filas = []
    for i in range(len(d)):
        dx, dy = _desplazamientos_m(float(d.longitude[i]), float(d.latitude[i]), d.longitude, d.latitude)
        for j in np.where((d.index > i) & (np.abs(dx) < lado_m) & (np.abs(dy) < lado_m))[0]:
            filas.append({"patch_id": d.patch_id[i], "otro_patch_id": d.patch_id[j], "clase": d.class_name[i],
                          "otra_clase": d.class_name[j], "dx_m": round(abs(float(dx[j]))), "dy_m": round(abs(float(dy[j]))),
                          "solape_pct": round(100 * (lado_m - abs(dx[j])) * (lado_m - abs(dy[j])) / lado_m ** 2, 1)})
    return pd.DataFrame(filas, columns=["patch_id", "otro_patch_id", "clase", "otra_clase", "dx_m", "dy_m", "solape_pct"])


def solapa_con(vigentes, lon, lat, lado_m=640.0):
    """True si la huella centrada en (lon, lat) se solapa con la de algun parche de `vigentes` (longitude, latitude)."""
    if len(vigentes) == 0:
        return False
    dx, dy = _desplazamientos_m(lon, lat, vigentes.longitude, vigentes.latitude)
    return bool(((np.abs(dx) < lado_m) & (np.abs(dy) < lado_m)).any())
