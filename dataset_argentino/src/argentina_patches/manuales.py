"""Candidatos MANUALES: sitios que el usuario elige a mano (p. ej. con Google Maps) y que entran al mismo flujo que el resto.

Un sitio manual NO se acepta automaticamente: pasa por los mismos chequeos objetivos (dentro de la region, fracciones de
WorldCover en la huella exacta, tope provincial, sin solape de huella con parches vigentes, distancia minima), se registra en
el manifiesto como 'selected' con su escena, se descarga con la ronda de v12 y lo revisa una persona en el visor.

Cada sitio puede declarar EXCEPCIONES explicitas (hoy solo `distancia_min`: decision del usuario de no exigir la distancia
minima a otros parches de su clase). Las excepciones quedan registradas en `manuales/asignados.csv` y deben declararse en la
tarjeta del dataset. El solape de huellas, la region, el tope provincial y el criterio de etiqueta no admiten excepcion.

Criterio de escena: `estacional` (como el resto: estacion menos representada) o `ndvi_bajo` (la escena valida con menor NDVI
medio en la huella, p. ej. para un cuerpo de agua sin vegetacion flotante). Nunca se relaja el umbral de nubes.

Origen y sesgo: son sitios no aleatorios elegidos por una persona; se registran como `selection_method = manual` y la fuente
del sitio (p. ej. Google Maps) queda en `label_source`. No se usan resultados de evaluacion del modelo.
"""
import datetime
import json
from collections import Counter
from pathlib import Path

import pandas as pd

from . import PIPELINE_VERSION
from .config import distancia_minima_km, tope_provincial
from .labels import candidato_wc, info_etiqueta
from .manifest import escribir_csv_atomico, log_event
from .reports import solapa_con
from .selection import _mes, elegir_escena, estacion_de_mes, haversine_km

COLUMNAS = ["nombre", "class_name", "latitude", "longitude", "fuente", "nota", "criterio_escena", "excepciones", "activo"]
CRITERIOS_ESCENA = ("estacional", "ndvi_bajo")
EXCEPCIONES_VALIDAS = ("distancia_min",)
RANK_MANUAL = 900            # selection_rank de los manuales = 900 + n (no choca con los rangos de la reserva)
TOL_DUPLICADO_M = 50.0


def leer_manuales(ruta):
    """CSV de sitios manuales (columnas en COLUMNAS). latitude/longitude en grados decimales (como los da Google Maps: lat, lon).
    `excepciones`: lista separada por ';' (vacio = ninguna). `activo`: si/no."""
    df = pd.read_csv(ruta, dtype=str, keep_default_na=False)
    faltan = set(COLUMNAS) - set(df.columns)
    if faltan:
        raise ValueError(f"faltan columnas en {ruta}: {sorted(faltan)}")
    df = df[COLUMNAS].copy()
    df["latitude"], df["longitude"] = df.latitude.astype(float), df.longitude.astype(float)
    df["activo"] = df.activo.str.strip().str.lower().isin(["si", "sí", "true", "1", "yes"])
    df["criterio_escena"] = df.criterio_escena.str.strip().replace("", "estacional")
    mal = set(df.criterio_escena) - set(CRITERIOS_ESCENA)
    if mal:
        raise ValueError(f"criterio_escena no valido: {sorted(mal)}; usar {CRITERIOS_ESCENA}")
    df["excepciones"] = [[e.strip() for e in s.split(";") if e.strip()] for s in df.excepciones]
    malas = {e for lst in df.excepciones for e in lst} - set(EXCEPCIONES_VALIDAS)
    if malas:
        raise ValueError(f"excepcion no valida: {sorted(malas)}; solo se admite {EXCEPCIONES_VALIDAS}")
    if not (df.latitude.between(-56, -21) & df.longitude.between(-74, -53)).all():
        raise ValueError("hay coordenadas fuera de Argentina: revisar el orden (latitud, longitud)")
    return df.reset_index(drop=True)


def _vigentes(man_df):
    return man_df[~man_df.status.isin(["rejected", "superseded"])]


def evaluar_manuales(df, cfg, rset, man_df, medir_fn):
    """Evalua los sitios activos (solo lectura). `medir_fn(DataFrame[longitude, latitude]) -> DataFrame con agua, construido`
    (Earth Engine: candidatos_osm.medir_fracciones_wc). Devuelve una fila por sitio con estado ok | rechazado | ya_cargado y
    los motivos. Los sitios ok se consideran vigentes para los siguientes del mismo lote (distancia/solape/tope entre manuales)."""
    act = df[df.activo].reset_index(drop=True)
    cols = ["nombre", "class_name", "region_id", "province_code", "province_name", "longitude", "latitude", "agua", "construido",
            "class_fraction", "dominant_code", "code_fractions", "dmin_km", "vecino", "estado", "motivos", "excepciones_usadas",
            "fuente", "nota", "criterio_escena", "excepciones"]
    if act.empty:
        return pd.DataFrame(columns=cols)
    med = medir_fn(act[["longitude", "latitude"]].copy()).reset_index(drop=True)
    vig = _vigentes(man_df)[["patch_id", "region_id", "class_name", "province_name", "longitude", "latitude", "status"]].copy()
    vig[["longitude", "latitude"]] = vig[["longitude", "latitude"]].astype(float)
    todos = man_df[man_df.status != "superseded"]
    filas = []
    for i, r in act.iterrows():
        motivos, exenc = [], []
        region = prov = None
        for it in cfg["regions"]["items"]:
            if rset.patch_inside(it["id"], r.longitude, r.latitude):
                region, prov = it["id"], rset.province_of(it["id"], r.longitude, r.latitude)
                break
        if region is None:
            motivos.append("fuera_de_regiones")
        # duplicado de un sitio ya cargado (idempotencia)
        mis = todos[todos.class_name == r.class_name]
        dup = None
        if len(mis):
            dd = haversine_km(r.latitude, r.longitude, mis.latitude.astype(float).to_numpy(), mis.longitude.astype(float).to_numpy()) * 1000
            if dd.min() <= TOL_DUPLICADO_M:
                dup = mis.patch_id.iloc[int(dd.argmin())]
        agua, cons = med.loc[i, "agua"], med.loc[i, "construido"]
        cf, dom, codfr, cumple = candidato_wc(cfg, r.class_name, agua, cons)
        if not cumple:
            motivos.append("criterio_wc")
        if solapa_con(vig[["longitude", "latitude"]], r.longitude, r.latitude):
            motivos.append("solapa_huella")
        dmin, vecino = None, None
        mismos = vig[vig.class_name == r.class_name]
        if len(mismos):
            d = haversine_km(r.latitude, r.longitude, mismos.latitude.to_numpy(), mismos.longitude.to_numpy())
            dmin, vecino = float(d.min()), mismos.patch_id.iloc[int(d.argmin())]
        if region and dmin is not None and dmin < distancia_minima_km(cfg, region, r.class_name):
            (exenc if "distancia_min" in r.excepciones else motivos).append("distancia_min")
        if region:
            cap = tope_provincial(cfg, region, r.class_name)
            en_prov = vig[(vig.region_id == region) & (vig.class_name == r.class_name) & (vig.province_name == prov[1])]
            if cap is not None and len(en_prov) >= cap:
                motivos.append("tope_provincial")
        estado = "ya_cargado" if dup else ("ok" if not motivos else "rechazado")
        filas.append({"nombre": r.nombre, "class_name": r.class_name, "region_id": region, "province_code": prov[0] if prov else None,
                      "province_name": prov[1] if prov else None, "longitude": r.longitude, "latitude": r.latitude,
                      "agua": agua, "construido": cons, "class_fraction": cf, "dominant_code": dom, "code_fractions": codfr,
                      "dmin_km": None if dmin is None else round(dmin, 2), "vecino": vecino, "estado": estado,
                      "motivos": ";".join(motivos) if not dup else f"ya_cargado:{dup}", "excepciones_usadas": ";".join(exenc),
                      "fuente": r.fuente, "nota": r.nota, "criterio_escena": r.criterio_escena, "excepciones": ";".join(r.excepciones)})
        if estado == "ok":
            vig.loc[len(vig)] = [f"manual_{i}", region, r.class_name, prov[1], r.longitude, r.latitude, "selected"]
    return pd.DataFrame(filas, columns=cols)


def elegir_escena_manual(opciones, criterio, cfg, usos, conteo, clave="manual"):
    """(opcion, estacion, tabla) o (None, None, tabla). Validas = cubren la huella, fraccion invalida <= max_invalid_fraction y
    cupo por escena. `ndvi_bajo`: la de menor NDVI medio (desempate: mayor fraccion valida). `estacional`: la estacion menos
    representada (como el resto). `tabla`: todas las escenas con su NDVI y si fueron validas/elegida."""
    est = cfg["sampling"]["seasons"]
    max_inv = cfg["imagery"]["pixel_cloud_shadow_mask"]["max_invalid_fraction"]
    cap = cfg["sampling"]["max_patches_per_scene"]
    tabla = pd.DataFrame([{"s2_id": o["s2_id"], "fecha": datetime.datetime.fromtimestamp(o["time"] / 1000, datetime.timezone.utc).strftime("%Y-%m-%d"),
                           "estacion": estacion_de_mes(_mes(o), est), "nube_escena": o.get("cloudy"), "valida": o.get("valid"),
                           "ndvi": o.get("ndvi"),
                           "usable": bool(o.get("covers")) and (1 - (o.get("valid") or 0)) <= max_inv and usos.get(o["s2_id"], 0) < cap}
                          for o in opciones], columns=["s2_id", "fecha", "estacion", "nube_escena", "valida", "ndvi", "usable"])
    tabla["elegida"] = False
    elegido = estacion = None
    if criterio == "ndvi_bajo":
        cand = [o for o in opciones if tabla.loc[tabla.s2_id == o["s2_id"], "usable"].any() and o.get("ndvi") is not None]
        if cand:
            elegido = min(cand, key=lambda o: (o["ndvi"], -(o.get("valid") or 0), o["s2_id"]))
            estacion = estacion_de_mes(_mes(elegido), est)
    else:
        objetivo = min(est, key=lambda e: (conteo.get(e, 0), e))
        res = elegir_escena(opciones, objetivo, clave, est, max_inv, cap, usos, conteo)
        if res:
            elegido, estacion = res[0], res[1]
    if elegido is not None:
        tabla.loc[tabla.s2_id == elegido["s2_id"], "elegida"] = True
    return elegido, estacion, tabla.sort_values("fecha").reset_index(drop=True)


def incorporar_manuales(man, cfg, config_hash, evaluados, opciones_fn, asignados_csv, escenas_dir=None, log_path=None):
    """Agrega al manifiesto los sitios `ok` (status 'selected', con escena) y registra `asignados.csv` (patch_id, nombre, fuente,
    nota, criterio, excepciones, NDVI y fecha de la escena). `opciones_fn(lon, lat, con_ndvi) -> opciones de escena`. Guarda el
    manifiesto tras cada sitio. Devuelve una fila por sitio con su resultado. Idempotente: los `ya_cargado` no se tocan."""
    resultados, asignados = [], []
    for r in evaluados[evaluados.estado == "ok"].itertuples():
        opciones = opciones_fn(r.longitude, r.latitude, r.criterio_escena == "ndvi_bajo")
        previos = _vigentes(man.df[(man.df.region_id == r.region_id) & (man.df.class_name == r.class_name)])
        usos, conteo = Counter(previos.sentinel2_image_id.dropna()), Counter(previos.season.dropna())
        o, est, tabla = elegir_escena_manual(opciones, r.criterio_escena, cfg, usos, conteo, f"manual|{r.longitude:.5f},{r.latitude:.5f}")
        if o is None:
            resultados.append({"nombre": r.nombre, "patch_id": None, "resultado": "sin_escena_valida"})
            continue
        existentes = [int(x.rsplit("_M", 1)[1]) for x in man.df.patch_id if str(x).startswith(f"{r.region_id}_{r.class_name}_M")]
        n = max(existentes, default=0) + 1
        pid = f"{r.region_id}_{r.class_name}_M{n:02d}"
        fecha = tabla.loc[tabla.elegida, "fecha"].iloc[0]
        _, anio, cod_json, mb_json = info_etiqueta(cfg, r.class_name)
        man.upsert(pid, region_id=r.region_id, class_name=r.class_name, province_code=r.province_code, province_name=r.province_name,
                   longitude=r.longitude, latitude=r.latitude, label_source=f"Selección manual ({r.fuente}) + ESA WorldCover v200",
                   label_year=anio, mapbiomas_codes=mb_json, label_codes=cod_json, osm_id=None, osm_tag=None,
                   class_fraction=r.class_fraction, dominant_code=r.dominant_code, code_fractions=r.code_fractions,
                   target_season=est, selection_rank=RANK_MANUAL + n, is_reserve=False, selection_method="manual",
                   pipeline_version=PIPELINE_VERSION, config_version=config_hash, attempts=0, status="selected", season=est,
                   season_reassigned=False, sentinel2_collection=cfg["imagery"]["collection"], sentinel2_image_id=o["s2_id"],
                   acquisition_date=fecha, scene_cloud_percent=o.get("cloudy"), pixel_valid_fraction=o["valid"],
                   band_names=json.dumps(cfg["imagery"]["bands_eurosat_ms_order"]))
        man.save()
        if escenas_dir is not None:
            Path(escenas_dir).mkdir(parents=True, exist_ok=True)
            tabla.to_csv(Path(escenas_dir) / f"{pid}.csv", index=False)
        asignados.append({"patch_id": pid, "nombre": r.nombre, "fuente": r.fuente, "nota": r.nota, "criterio_escena": r.criterio_escena,
                          "excepciones": r.excepciones_usadas, "ndvi_escena": o.get("ndvi"), "fecha_escena": fecha,
                          "agregado": datetime.datetime.now().isoformat(timespec="seconds")})
        resultados.append({"nombre": r.nombre, "patch_id": pid, "resultado": "cargado", "fecha_escena": fecha, "ndvi_escena": o.get("ndvi")})
        if log_path:
            log_event(log_path, evento="manual_cargado", patch_id=pid, nombre=r.nombre)
    if asignados:
        ruta = Path(asignados_csv)
        previo = pd.read_csv(ruta, dtype=str, keep_default_na=False) if ruta.exists() else pd.DataFrame()
        escribir_csv_atomico(pd.concat([previo, pd.DataFrame(asignados).astype(str)], ignore_index=True), ruta)
    return pd.DataFrame(resultados, columns=["nombre", "patch_id", "resultado", "fecha_escena", "ndvi_escena"])


def leer_asignados(ruta):
    """DataFrame de manuales/asignados.csv (vacio si no existe)."""
    ruta = Path(ruta)
    if not ruta.exists():
        return pd.DataFrame(columns=["patch_id", "nombre", "fuente", "nota", "criterio_escena", "excepciones", "ndvi_escena", "fecha_escena", "agregado"])
    return pd.read_csv(ruta, dtype=str, keep_default_na=False)


def parches_con_excepcion(asignados, excepcion="distancia_min"):
    """Conjunto de patch_id de manuales que declararon la excepcion (para que el QC final no los marque)."""
    return {r.patch_id for r in asignados.itertuples() if excepcion in [e.strip() for e in str(r.excepciones).split(";")]}


def reintentar_otra_fecha(man, cfg, config_hash, patch_id, opciones_fn, asignados_csv, escenas_dir=None, log_path=None):
    """Nuevo parche manual del MISMO sitio con otra escena: para cuando la fecha elegida no sirvio (p. ej. vegetacion flotante
    visible). El parche anterior debe estar `rejected` (la decision queda en review.csv). Se excluyen las escenas ya usadas por
    cualquier intento de ese sitio y se aplica el mismo criterio (`ndvi_bajo` o `estacional`) y el mismo umbral de nubes.
    Devuelve el patch_id nuevo o None (sin escena valida: se informa, no se relaja nada)."""
    asig = leer_asignados(asignados_csv)
    if patch_id not in set(asig.patch_id):
        raise ValueError(f"{patch_id} no es un parche manual registrado en {asignados_csv}")
    viejo = man.row(patch_id)
    if viejo["status"] != "rejected":
        raise ValueError(f"{patch_id} esta en estado {viejo['status']}: rechazarlo en el visor antes de pedir otra fecha")
    a = asig[asig.patch_id == patch_id].iloc[0]
    lon, lat = float(viejo["longitude"]), float(viejo["latitude"])
    mismos = man.df[(man.df.class_name == viejo["class_name"]) & (man.df.selection_method.astype(str) == "manual")]
    d = haversine_km(lat, lon, mismos.latitude.astype(float).to_numpy(), mismos.longitude.astype(float).to_numpy()) * 1000
    usadas = set(mismos[d <= TOL_DUPLICADO_M].sentinel2_image_id.dropna())
    opciones = [o for o in opciones_fn(lon, lat, a.criterio_escena == "ndvi_bajo") if o["s2_id"] not in usadas]
    previos = _vigentes(man.df[(man.df.region_id == viejo["region_id"]) & (man.df.class_name == viejo["class_name"])])
    o, est, tabla = elegir_escena_manual(opciones, a.criterio_escena, cfg, Counter(previos.sentinel2_image_id.dropna()),
                                         Counter(previos.season.dropna()), f"manual|{lon:.5f},{lat:.5f}|reintento")
    if o is None:
        return None
    existentes = [int(x.rsplit("_M", 1)[1]) for x in man.df.patch_id if str(x).startswith(f"{viejo['region_id']}_{viejo['class_name']}_M")]
    n = max(existentes, default=0) + 1
    pid = f"{viejo['region_id']}_{viejo['class_name']}_M{n:02d}"
    fecha = tabla.loc[tabla.elegida, "fecha"].iloc[0]
    campos = {k: viejo[k] for k in ("region_id", "class_name", "province_code", "province_name", "longitude", "latitude", "label_source",
                                    "label_year", "mapbiomas_codes", "label_codes", "class_fraction", "dominant_code", "code_fractions")}
    man.upsert(pid, **campos, osm_id=None, osm_tag=None, target_season=est, selection_rank=RANK_MANUAL + n, is_reserve=False,
               selection_method="manual", pipeline_version=PIPELINE_VERSION, config_version=config_hash, attempts=0, status="selected",
               season=est, season_reassigned=False, sentinel2_collection=cfg["imagery"]["collection"], sentinel2_image_id=o["s2_id"],
               acquisition_date=fecha, scene_cloud_percent=o.get("cloudy"), pixel_valid_fraction=o["valid"],
               band_names=json.dumps(cfg["imagery"]["bands_eurosat_ms_order"]))
    man.save()
    if escenas_dir is not None:
        Path(escenas_dir).mkdir(parents=True, exist_ok=True)
        tabla.to_csv(Path(escenas_dir) / f"{pid}.csv", index=False)
    fila = {"patch_id": pid, "nombre": a.nombre, "fuente": a.fuente, "nota": f"{a.nota} | reintento de {patch_id} con otra fecha".strip(" |"),
            "criterio_escena": a.criterio_escena, "excepciones": a.excepciones, "ndvi_escena": o.get("ndvi"), "fecha_escena": fecha,
            "agregado": datetime.datetime.now().isoformat(timespec="seconds")}
    escribir_csv_atomico(pd.concat([asig, pd.DataFrame([fila]).astype(str)], ignore_index=True), asignados_csv)
    if log_path:
        log_event(log_path, evento="manual_reintento", patch_id=pid, anterior=patch_id)
    return pid
