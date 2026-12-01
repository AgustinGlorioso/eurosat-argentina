"""Orquestacion de las etapas de busqueda, seleccion y asignacion de escena.

Las operaciones que usan Earth Engine se inyectan como funciones (ver ee_ops.py), de modo que la
logica se prueba localmente con funciones falsas."""
import datetime
import hashlib
import json
import shutil
from pathlib import Path
from collections import Counter

import numpy as np
import pandas as pd

from . import PIPELINE_VERSION
from .config import distancia_minima_km, tope_provincial
from .labels import METODO_FRACCION_WC, candidato_wc, info_etiqueta
from .manifest import escribir_csv_atomico, log_event
from .selection import METODOS_SELECCION, elegir_escena, estaciones_balanceadas


# v2: fraccion = clase / total del histograma (v1 dividia por 455 px fijos e inflaba la fraccion)
METODO_FRACCION = "hist_total_v2"
METODOS_FRACCION_VALIDOS = {METODO_FRACCION, METODO_FRACCION_WC}  # el segundo: clases OSM + WorldCover


def patch_id_de(region_id, class_name, rank):
    return f"{region_id}_{class_name}_{rank:04d}"


def margen_prefiltro(cfg, region_id, class_name):
    """Margen del prefiltro de la etapa 1 (umbral - margen). Admite excepciones por combinacion en
    sampling.prefilter_margin_overrides ('Region/Clase': margen). El umbral EXACTO de homogeneidad no cambia."""
    ov = cfg["sampling"].get("prefilter_margin_overrides") or {}
    return ov.get(f"{region_id}/{class_name}", cfg["sampling"]["prefilter_margin"])


def _construir_candidatos(region_id, class_name, cfg, rset, buscar, medir, margen):
    clase = cfg["labels"]["classes"][class_name]
    umbral = clase["homogeneity_threshold"]
    df = buscar(clase["mapbiomas_codes"], region_id, max(umbral - margen, 0.0),
                cfg["sampling"]["max_candidates_per_class_region"], cfg["sampling"]["random_seed"])
    df = df.drop_duplicates(["longitude", "latitude"]).reset_index(drop=True)
    df.insert(0, "class_name", class_name)
    df.insert(0, "region_id", region_id)
    df["inside_region"] = [rset.patch_inside(region_id, lo, la) for lo, la in zip(df.longitude, df.latitude)]
    prov = [rset.province_of(region_id, lo, la) for lo, la in zip(df.longitude, df.latitude)]
    df["province_code"] = [p[0] for p in prov]
    df["province_name"] = [p[1] for p in prov]
    dentro = df[df.inside_region]
    if len(dentro):
        medido = medir(dentro.copy(), clase["mapbiomas_codes"])
        for col in ("class_fraction", "dominant_code", "code_fractions"):
            df[col] = medido[col].reindex(df.index)
    else:
        for col in ("class_fraction", "dominant_code", "code_fractions"):
            df[col] = np.nan
    df["fraction_method"] = METODO_FRACCION
    df["prefilter_margin"] = margen
    df["passes"] = df.inside_region & (df.class_fraction.fillna(0) >= umbral)
    df["reject_reason"] = np.select([~df.inside_region, ~df.passes], ["outside_region", "low_homogeneity"], "")
    return df


def candidatos_combo(region_id, class_name, cfg, rset, buscar, medir, out_dir, log_path=None):
    """Candidatos de una combinacion region x clase. Reanudable: si el CSV existe, se reutiliza.

    buscar(codigos, region_id, umbral_prefiltro, n, seed) -> DataFrame(longitude, latitude)
    medir(df, codigos) -> df + class_fraction, dominant_code, code_fractions (sobre la huella exacta)"""
    ruta = out_dir / f"{region_id}__{class_name}.csv"
    if ruta.exists():
        previo = pd.read_csv(ruta, dtype={"province_code": str})
        if "fraction_method" not in previo or not set(previo["fraction_method"].dropna()) <= METODOS_FRACCION_VALIDOS:
            raise RuntimeError(
                f"{ruta.name} se calculo con un metodo de fraccion anterior (inflaba la fraccion de clase en "
                f"1/cos(lat)). Archivar la corrida con pipeline.archivar_corrida(...) y regenerar.")
        return previo
    df = _construir_candidatos(region_id, class_name, cfg, rset, buscar, medir,
                               margen_prefiltro(cfg, region_id, class_name))
    escribir_csv_atomico(df, ruta)
    if log_path:
        log_event(log_path, evento="candidatos", region=region_id, clase=class_name, n=len(df),
                  pasan=int(df.passes.sum()))
    return df


def explorar_prefiltro(region_id, class_name, margenes, cfg, rset, buscar, medir, out_dir=None, ocupados=None):
    """Experimento de solo lectura: cuantos candidatos aparecen al ampliar el margen del prefiltro.

    No toca los candidatos oficiales. Si out_dir se indica, guarda un CSV por margen (sin sobrescribir).
    Devuelve (resumen, {margen: candidatos}). 'tope' = la etapa 1 devolvio el maximo permitido, asi que
    puede haber mas celdas que las vistas."""
    n_max = cfg["sampling"]["max_candidates_per_class_region"]
    filas, pools = [], {}
    for m in margenes:
        df = _construir_candidatos(region_id, class_name, cfg, rset, buscar, medir, m)
        pools[m] = df
        if out_dir is not None:
            ruta = Path(out_dir) / f"{region_id}__{class_name}__margen_{m:.2f}.csv"
            if not ruta.exists():
                escribir_csv_atomico(df, ruta)
        sel, _ = seleccionar_combo(df, region_id, class_name, cfg, ocupados)
        filas.append({"margen": m, "umbral_prefiltro": round(max(cfg["labels"]["classes"][class_name]["homogeneity_threshold"] - m, 0.0), 2),
                      "candidatos": len(df), "dentro_region": int(df.inside_region.sum()), "pasan": int(df.passes.sum()),
                      "principales_10km": int((~sel.is_reserve).sum()) if len(sel) else 0,
                      "reserva_10km": int(sel.is_reserve.sum()) if len(sel) else 0, "tope": len(df) >= n_max})
    return pd.DataFrame(filas), pools


def seleccionar_combo(df, region_id, class_name, cfg, ocupados=None, n_principales=None, n_reserva=None, rank_inicial=1,
                      cuenta_previa=None):
    """Seleccion espacial + estacion objetivo. Devuelve (seleccion, motivos de no seleccion).

    Los primeros `cuota` parches (rank 1..cuota) son los principales; despues viene la reserva
    (is_reserve=True, hasta cuota x (reserve_factor-1)), que se extrae solo a demanda. La distancia
    minima rige entre principales y reserva. El tope por provincia rige dentro de cada lista y debe
    volver a verificarse sobre los parches ACEPTADOS al reponer con reserva.

    Para una RESELECCION (p. ej. Industrial tras el piloto): n_principales / n_reserva fijan cuantos nuevos se piden (por
    defecto la cuota y cuota x (reserve_factor - 1)), rank_inicial evita chocar con los patch_id ya existentes y
    cuenta_previa ({province_code: n}) suma lo ya aceptado al tope provincial. `ocupados` = puntos ya tomados."""
    metodo = cfg["sampling"]["selection_method"]
    fn = METODOS_SELECCION[metodo]
    elegibles = df[df.passes].copy()
    cap = tope_provincial(cfg, region_id, class_name)
    n = cfg["sampling"]["target_accepted_per_class_per_region"]
    n_res = int(round(n * (cfg["sampling"]["reserve_factor"] - 1))) if n_reserva is None else n_reserva
    n = n if n_principales is None else n_principales
    seed, min_km = cfg["sampling"]["random_seed"], distancia_minima_km(cfg, region_id, class_name)
    idx1, _ = fn(elegibles, n, min_km, seed, cap, ocupados, cuenta_previa=cuenta_previa)
    resto = elegibles.drop(index=idx1)
    pts1 = elegibles.loc[idx1, ["longitude", "latitude"]]
    ocup2 = pts1 if ocupados is None else pd.concat([ocupados, pts1])
    idx2, motivo = fn(resto, n_res, min_km, seed + 1, cap, ocup2, cuenta_previa=cuenta_previa) if n_res > 0 else ([], {})
    sel = elegibles.loc[idx1 + idx2].copy()
    sel["rank"] = range(rank_inicial, rank_inicial + len(sel))
    sel["is_reserve"] = [False] * len(idx1) + [True] * len(idx2)
    sel["patch_id"] = [patch_id_de(region_id, class_name, r) for r in sel["rank"]]
    est = cfg["sampling"]["seasons"]
    sel["target_season"] = (estaciones_balanceadas(len(idx1), est, region_id, class_name)
                            + estaciones_balanceadas(len(idx2), est, region_id, class_name))
    sel["selection_method"] = metodo
    return sel, motivo


def _fecha(opcion):
    return datetime.datetime.fromtimestamp(opcion["time"] / 1000, datetime.timezone.utc).strftime("%Y-%m-%d")


def asignar_escenas(sel, cfg, config_hash, manifest, opciones_fn, cache_dir, log_path=None, max_filas=None,
                    incluir_reserva=False):
    """Asigna una escena a cada parche seleccionado y lo registra en el manifiesto (status 'selected').

    opciones_fn(lon, lat) -> lista de {s2_id, time, cloudy, valid, covers}. Cacheado en disco.
    Reanudable: los parches ya presentes en el manifiesto no se recalculan. La reserva solo se procesa
    con incluir_reserva=True (a demanda). La cache se indexa por patch_id + coordenadas, de modo que una
    seleccion distinta nunca reutiliza escenas de otro punto."""
    estaciones = cfg["sampling"]["seasons"]
    max_inv = cfg["imagery"]["pixel_cloud_shadow_mask"]["max_invalid_fraction"]
    cap = cfg["sampling"]["max_patches_per_scene"]
    hechos = 0
    if not incluir_reserva and "is_reserve" in sel:
        sel = sel[~sel.is_reserve.astype(bool)]
    for _, r in sel.sort_values("rank").iterrows():
        if r.patch_id in manifest:
            continue
        if max_filas is not None and hechos >= max_filas:
            break
        clave = hashlib.sha1(f"{r.longitude:.6f},{r.latitude:.6f}".encode()).hexdigest()[:8]
        cache = cache_dir / f"{r.patch_id}_{clave}.json"
        if cache.exists():
            opciones = json.loads(cache.read_text(encoding="utf-8"))
        else:
            opciones = opciones_fn(r.longitude, r.latitude)
            cache_dir.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(opciones), encoding="utf-8")
        previos = manifest.df[(manifest.df.region_id == r.region_id) & (manifest.df.class_name == r.class_name)
                              & ~manifest.df.status.isin(["rejected", "superseded"])]
        usos = Counter(previos.sentinel2_image_id.dropna())
        conteo = Counter(previos.season.dropna())
        fuente, anio, cod_json, mb_json = info_etiqueta(cfg, r.class_name)
        osm_id = r.get("osm_id")
        base = dict(region_id=r.region_id, class_name=r.class_name, province_code=r.province_code,
                    province_name=r.province_name, longitude=r.longitude, latitude=r.latitude,
                    label_source=fuente, label_year=anio, mapbiomas_codes=mb_json, label_codes=cod_json,
                    osm_id=None if osm_id is None or pd.isna(osm_id) else str(osm_id).removesuffix(".0"),
                    osm_tag=cfg["labels"]["classes"][r.class_name].get("osm_tag"),
                    class_fraction=r.class_fraction, dominant_code=r.dominant_code,
                    code_fractions=r.code_fractions, target_season=r.target_season,
                    selection_rank=int(r["rank"]), is_reserve=bool(r.get("is_reserve", False)),
                    selection_method=r.get("selection_method"),
                    pipeline_version=PIPELINE_VERSION, config_version=config_hash, attempts=0)
        res = elegir_escena(opciones, r.target_season, r.patch_id, estaciones, max_inv, cap, usos, conteo)
        if res is None:
            manifest.upsert(r.patch_id, **base, status="rejected", error_message="no_valid_scene")
            evento = "sin_escena"
        else:
            o, est, reasignada = res
            manifest.upsert(
                r.patch_id, **base, status="selected", season=est, season_reassigned=bool(reasignada),
                sentinel2_collection=cfg["imagery"]["collection"], sentinel2_image_id=o["s2_id"],
                acquisition_date=_fecha(o), scene_cloud_percent=o.get("cloudy"), pixel_valid_fraction=o["valid"],
                band_names=json.dumps(cfg["imagery"]["bands_eurosat_ms_order"]))
            evento = "escena_asignada"
        manifest.save()  # tras cada parche: una interrupcion no pierde trabajo
        if log_path:
            log_event(log_path, evento=evento, patch_id=r.patch_id)
        hechos += 1
    return manifest


def archivar_si_metodo_distinto(meta_dir, metodo, marca=None):
    """Si las selecciones guardadas fueron hechas con otro metodo, MUEVE (no borra) selection/,
    scene_options/ y patch_manifest.csv a archive_<metodo previo>_<marca>/. Se niega si el manifiesto
    ya tiene parches descargados o revisados (moverlo dejaria archivos huerfanos)."""
    meta_dir = Path(meta_dir)
    archivos = sorted((meta_dir / "selection").glob("*.csv")) if (meta_dir / "selection").exists() else []
    if not archivos:
        return None
    cols = pd.read_csv(archivos[0], nrows=1)
    previo = cols["selection_method"].iloc[0] if "selection_method" in cols else "maximin_v0"
    if previo == metodo:
        return None
    ruta_m = meta_dir / "patch_manifest.csv"
    if ruta_m.exists():
        avanzados = set(pd.read_csv(ruta_m, usecols=["status"])["status"]) - {"selected", "rejected", "candidate"}
        if avanzados:
            raise RuntimeError(f"el manifiesto tiene estados {sorted(avanzados)}; no se archiva automaticamente")
    marca = marca or datetime.datetime.now().strftime("%Y%m%d_%H%M")
    destino = meta_dir / f"archive_{previo}_{marca}"
    destino.mkdir(parents=True, exist_ok=False)
    for nombre in ("selection", "scene_options", "patch_manifest.csv"):
        if (meta_dir / nombre).exists():
            shutil.move(str(meta_dir / nombre), str(destino / nombre))
    return destino


def archivar_corrida(meta_dir, raw_dir, etiqueta, confirmar=False, marca=None):
    """Mueve (NO borra) los datos de la corrida actual a data/archive_<etiqueta>_<marca>/{metadata,raw}.

    Incluye todo lo que hay en meta_dir (candidatos, selecciones, escenas, manifiesto, review.csv) y raw_dir,
    salvo carpetas archive_* previas. Con confirmar=False solo devuelve la lista de movimientos."""
    meta_dir, raw_dir = Path(meta_dir), Path(raw_dir)
    marca = marca or datetime.datetime.now().strftime("%Y%m%d_%H%M")
    destino = meta_dir.parent / f"archive_{etiqueta}_{marca}"
    movimientos = [(p, destino / "metadata" / p.name) for p in sorted(meta_dir.iterdir())
                   if not p.name.startswith("archive_")] if meta_dir.exists() else []
    if raw_dir.exists() and any(raw_dir.iterdir()):
        movimientos.append((raw_dir, destino / "raw"))
    if confirmar:
        if destino.exists():
            raise FileExistsError(f"{destino} ya existe")
        for origen, dest in movimientos:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(origen), str(dest))
    return movimientos


def corrida_con_fraccion_vieja(meta_dir):
    """True si algun CSV de candidatos existente no fue calculado con METODO_FRACCION. Evita archivar
    por error una corrida ya regenerada."""
    archivos = sorted((Path(meta_dir) / "candidates").glob("*.csv"))
    for f in archivos:
        cols = pd.read_csv(f, nrows=0).columns
        if "fraction_method" not in cols or not set(pd.read_csv(f, usecols=["fraction_method"]).fraction_method) <= METODOS_FRACCION_VALIDOS:
            return True
    return False


def reserva_respetando_tope(sel, man_df, n, cap, region_id, class_name):
    """Siguientes `n` parches de la reserva (por rank) aun fuera del manifiesto cuya provincia no alcanzo el tope.

    El conteo por provincia incluye los aceptados y los que estan en curso (selected/downloaded/needs_review) de la
    combinacion. Sin esto, la reserva (sorteada con su propio tope) puede empujar una provincia por encima de
    province_cap_per_class al reponer rechazos."""
    previos = man_df[(man_df.region_id == region_id) & (man_df.class_name == class_name)
                     & man_df.status.isin(["accepted", "needs_review", "selected", "downloaded"])]
    cuenta = Counter(previos.province_name)
    cand = sel[sel.is_reserve.astype(bool) & ~sel.patch_id.isin(man_df.patch_id)].sort_values("rank")
    elegidos = []
    for _, r in cand.iterrows():
        if cap is not None and cuenta[r.province_name] >= cap:
            continue
        elegidos.append(r)
        cuenta[r.province_name] += 1
        if len(elegidos) == n:
            break
    return pd.DataFrame(elegidos, columns=sel.columns)


def candidatos_wc(region_id, class_name, medidos, cfg, rset):
    """Candidatos de una clase OSM + WorldCover a partir de puntos ya medidos (agua, construido) en la huella exacta.

    `medidos`: DataFrame con longitude, latitude, agua, construido (y opcionalmente osm_id, provincia_iso: queda como
    osm_provincia_iso). Devuelve el mismo esquema que `candidatos_combo` para reusar seleccionar_combo y
    asignar_escenas. inside_region y provincia se recalculan con la region versionada (huella exacta, QC #3)."""
    df = medidos.drop_duplicates(["longitude", "latitude"]).reset_index(drop=True).copy()
    if "provincia_iso" in df:
        df = df.rename(columns={"provincia_iso": "osm_provincia_iso"})
    df.insert(0, "class_name", class_name)
    df.insert(0, "region_id", region_id)
    df["inside_region"] = [rset.patch_inside(region_id, lo, la) for lo, la in zip(df.longitude, df.latitude)]
    prov = [rset.province_of(region_id, lo, la) for lo, la in zip(df.longitude, df.latitude)]
    df["province_code"] = [p[0] for p in prov]
    df["province_name"] = [p[1] for p in prov]
    res = [candidato_wc(cfg, class_name, a, c) for a, c in zip(df.agua, df.construido)]
    df["class_fraction"] = [r[0] for r in res]
    df["dominant_code"] = [r[1] for r in res]
    df["code_fractions"] = [r[2] for r in res]
    cumple = pd.Series([r[3] for r in res], index=df.index, dtype=bool)
    df["fraction_method"] = METODO_FRACCION_WC
    min_lado = cfg["labels"]["classes"][class_name].get("osm_min_side_m")
    if min_lado:   # ej. Industrial: el poligono OSM de origen debe medir al menos osm_min_side_m en su lado mayor
        if not {"ancho_m", "alto_m"} <= set(df.columns):
            raise ValueError(f"{class_name} exige osm_min_side_m pero los puntos medidos no traen ancho_m/alto_m")
        df["lado_max_m"] = df[["ancho_m", "alto_m"]].max(axis=1)
        df["osm_min_side_m"] = min_lado
        lado_ok = df.lado_max_m.fillna(0) >= min_lado
    else:
        lado_ok = pd.Series(True, index=df.index)
    df["passes"] = df.inside_region & cumple & lado_ok
    df["reject_reason"] = np.select([~df.inside_region, ~cumple, ~lado_ok], ["outside_region", "criterion_not_met", "osm_polygon_too_small"], "")
    return df


def candidatos_combo_wc(region_id, class_name, medidos, cfg, rset, out_dir, log_path=None):
    """Como candidatos_combo pero para clases OSM + WorldCover. Reanudable: si el CSV existe se lee (medidos puede ser None)."""
    ruta = Path(out_dir) / f"{region_id}__{class_name}.csv"
    if ruta.exists():
        previo = pd.read_csv(ruta, dtype={"province_code": str})
        if not set(previo["fraction_method"].dropna()) <= METODOS_FRACCION_VALIDOS:
            raise RuntimeError(f"{ruta.name} se calculo con un metodo de fraccion no reconocido")
        return previo
    if medidos is None:
        raise FileNotFoundError(f"no hay candidatos guardados en {ruta} y no se pasaron puntos medidos")
    df = candidatos_wc(region_id, class_name, medidos, cfg, rset)
    escribir_csv_atomico(df, ruta)
    if log_path:
        log_event(log_path, evento="candidatos_wc", region=region_id, clase=class_name, n=len(df), pasan=int(df.passes.sum()))
    return df


def reserva_sin_solape(sel, man_df, n, cap, region_id, class_name, excluir_ids=(), lado_m=640.0):
    """Siguientes `n` parches de la reserva (por rank) que respetan el tope provincial (reserva_respetando_tope) y cuya
    huella NO se solapa con la de ningun parche vigente (no rejected/superseded) ni con los ya elegidos.
    `excluir_ids`: parches que se estan reemplazando (no cuentan como vigentes ni para el tope)."""
    from .reports import solapa_con
    man_df = man_df[~man_df.patch_id.isin(list(excluir_ids))]
    vig = man_df[~man_df.status.isin(["rejected", "superseded"])][["longitude", "latitude"]].astype(float)
    todos = reserva_respetando_tope(sel, man_df, len(sel), cap, region_id, class_name)
    elegidos = []
    for _, r in todos.iterrows():
        if solapa_con(vig, float(r.longitude), float(r.latitude), lado_m):
            continue
        elegidos.append(r)
        vig = pd.concat([vig, pd.DataFrame({"longitude": [float(r.longitude)], "latitude": [float(r.latitude)]})], ignore_index=True)
        if len(elegidos) == n:
            break
    return pd.DataFrame(elegidos, columns=sel.columns)
