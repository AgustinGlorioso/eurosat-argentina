"""Ensamblado final: control de calidad del conjunto aceptado, tablas resumen y exportacion.

Todo es de solo lectura sobre data/raw salvo exportar_aceptados, que COPIA (nunca mueve ni sobrescribe)."""
import datetime
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import shapely
from pyproj import Transformer

from . import PIPELINE_VERSION
from .config import sha256_file
from .selection import haversine_km


def huellas_lonlat(df):
    """Poligono lon/lat de la huella exacta de cada parche, desde crs + transform + tamano del manifiesto."""
    out = []
    for _, r in df.iterrows():
        t = json.loads(r["transform"])
        w, h, x0, y0, dx, dy = int(r["width"]), int(r["height"]), t[2], t[5], t[0], t[4]
        esq = [(x0, y0), (x0 + w * dx, y0), (x0 + w * dx, y0 + h * dy), (x0, y0 + h * dy)]
        tr = Transformer.from_crs(r["crs"], "EPSG:4326", always_xy=True)
        out.append(shapely.Polygon([tr.transform(x, y) for x, y in esq]))
    return out


def control_calidad_final(aceptados, min_km, distancias=None, pares_exentos=None):
    """QC 5 y 6 de CLAUDE.md sobre los aceptados: duplicados, huellas superpuestas, distancias y diversidad.

    La distancia minima rige entre parches de la MISMA clase; entre clases distintas solo se informa.
    `distancias` ({(region, clase): km}, p. ej. las excepciones declaradas en sampling.min_center_distance_km_overrides)
    cambia el umbral de una combinacion; para un par se usa el menor de los dos umbrales.
    `pares_exentos` (conjunto de patch_id, p. ej. manuales con la excepcion `distancia_min`): un par de la misma clase en el que
    alguno figure aqui no se marca como cercano; se informa aparte en `pares_exentos_por_excepcion`."""
    a = aceptados.reset_index(drop=True)
    n = len(a)
    res = {"n": n,
           "sha_s2_duplicados": a[a.sha256_s2.duplicated(keep=False)].patch_id.tolist(),
           "sha_label_duplicados": a[a.sha256_label.duplicated(keep=False)].patch_id.tolist(),
           "coordenadas_duplicadas": a[a.duplicated(["longitude", "latitude"], keep=False)].patch_id.tolist()}
    pol = huellas_lonlat(a)
    tree = shapely.STRtree(pol)
    res["huellas_superpuestas"] = [(a.patch_id[i], a.patch_id[j]) for i, j in zip(*tree.query(pol, predicate="intersects")) if i < j]
    lat, lon = a.latitude.astype(float).to_numpy(), a.longitude.astype(float).to_numpy()
    D = np.array([haversine_km(lat[i], lon[i], lat, lon) for i in range(n)])
    np.fill_diagonal(D, np.inf)
    res["distancia_min_km"] = float(D.min()) if n > 1 else None
    cl = a.class_name.to_numpy()
    umbral = np.array([float((distancias or {}).get((r, c), min_km)) for r, c in zip(a.region_id, a.class_name)])
    cerca = [(i, j) for i, j in zip(*np.where(np.triu(D < np.minimum.outer(umbral, umbral))))]
    par = lambda i, j: (a.patch_id[i], a.patch_id[j], round(float(D[i, j]), 2))  # noqa: E731
    exentos = set(pares_exentos or ())
    misma = [(i, j) for i, j in cerca if cl[i] == cl[j]]
    res["pares_misma_clase_cerca"] = [par(i, j) for i, j in misma if a.patch_id[i] not in exentos and a.patch_id[j] not in exentos]
    res["pares_exentos_por_excepcion"] = [par(i, j) for i, j in misma if a.patch_id[i] in exentos or a.patch_id[j] in exentos]
    res["pares_otra_clase_cerca"] = [par(i, j) for i, j in cerca if cl[i] != cl[j]]
    vc = a.sentinel2_image_id.value_counts()
    res["escenas_repetidas"] = vc[vc > 1].to_dict()
    res["fechas_distintas"] = int(a.acquisition_date.nunique())
    res["por_mes"] = a.acquisition_date.str[:7].value_counts().sort_index().to_dict()
    res["ok"] = not (res["sha_s2_duplicados"] or res["sha_label_duplicados"] or res["coordenadas_duplicadas"]
                     or res["huellas_superpuestas"] or res["pares_misma_clase_cerca"])
    return res


def tablas_resumen(man_df, candidatos, selecciones, cfg):
    """Tablas region x clase (CLAUDE.md QC 7): embudo, rechazos, provincias, estaciones, codigos, ambiguos."""
    ov = cfg["sampling"].get("quota_overrides") or {}
    cuota = cfg["sampling"]["target_accepted_per_class_per_region"]
    g = man_df.groupby(["region_id", "class_name"])
    filas = []
    for (rid, clase), d in g:
        c = candidatos[(rid, clase)]
        s = selecciones[(rid, clase)]
        obj = ov.get(f"{rid}/{clase}", cuota)
        acept = int((d.status == "accepted").sum())
        filas.append({"region": rid, "clase": clase, "candidatos": len(c), "pasan_umbral": int(c.passes.sum()),
                      "principales_10km": int((~s.is_reserve.astype(bool)).sum()),
                      "reserva_10km": int(s.is_reserve.astype(bool).sum()),
                      "descargados": int(d.raw_path.notna().sum()), "aceptados": acept,
                      "rechazados": int((d.status == "rejected").sum()), "errores": int((d.status == "error").sum()),
                      "reserva_usada": int(d.is_reserve.astype(str).eq("True").sum()),
                      "manuales": int(((d.status == "accepted") & (d.selection_method.astype(str) == "manual")).sum()), "objetivo": obj,
                      "cumple": acept >= obj,
                      "nota": "cuota reconocida" if f"{rid}/{clase}" in ov else ""})
    a = man_df[man_df.status == "accepted"]
    return {
        "embudo": pd.DataFrame(filas),
        "rechazos": man_df[man_df.status == "rejected"].groupby(["region_id", "class_name", "review_reason"]).size().rename("n").reset_index(),
        "provincias": a.groupby(["region_id", "class_name", "province_name"]).size().rename("aceptados").reset_index(),
        "estaciones": a.groupby(["region_id", "class_name", "season"]).size().rename("aceptados").reset_index(),
        "codigos": a.groupby(["region_id", "class_name", "dominant_code"]).size().rename("aceptados").reset_index(),
        "ambiguos": a[a.review_reason == "ambiguous_label"][["patch_id", "dominant_code", "review_note"]].reset_index(drop=True),
    }


def _orden_clases(cfg):
    return {c: i for i, c in enumerate(cfg["labels"]["eurosat_class_order"])}


def exportar_aceptados(man_df, raiz, processed_dir, cfg, config_hash, nombre="dataset_argentina_v1", confirmar=False, manuales=None):
    """COPIA los aceptados (S2 + etiquetas) a processed_dir/<nombre>/<region>/<clase>/ y escribe el indice CSV.

    Idempotente: si un destino existe con el mismo hash se omite; con otro hash se aborta (no se sobrescribe).
    Con confirmar=False solo devuelve el plan. Devuelve (plan DataFrame, faltantes).
    `manuales` (manuales/asignados.csv leido con manuales.leer_asignados): agrega al indice el nombre del sitio y sus excepciones."""
    info_man = {} if manuales is None else {r.patch_id: (r.nombre, r.excepciones) for r in manuales.itertuples()}
    a = man_df[man_df.status == "accepted"].copy().sort_values(["region_id", "class_name", "patch_id"])
    raiz, dest = Path(raiz), Path(processed_dir) / nombre
    orden = _orden_clases(cfg)
    filas, faltantes = [], []
    for _, r in a.iterrows():
        rel = f"{r.region_id}/{r.class_name}/{r.patch_id}"
        s2o, mbo = raiz / r.raw_path, raiz / r.label_raster_path
        if not (s2o.exists() and mbo.exists()):
            faltantes.append(r.patch_id)
        filas.append({"patch_id": r.patch_id, "region_id": r.region_id, "class_name": r.class_name,
                      "class_id": orden[r.class_name], "province": r.province_name, "longitude": r.longitude,
                      "latitude": r.latitude, "season": r.season, "acquisition_date": r.acquisition_date,
                      "sentinel2_image_id": r.sentinel2_image_id, "scene_cloud_percent": r.scene_cloud_percent,
                      "dominant_code": r.dominant_code, "class_fraction": r.class_fraction,
                      "ambiguous_label": r.review_reason == "ambiguous_label",
                      "from_reserve": str(r.is_reserve) == "True", "crs": r.crs,
                      "file_s2": f"{rel}.tif", "file_labels": f"{rel}_mb.tif",
                      "sha256_s2": r.sha256_s2, "sha256_labels": r.sha256_label,
                      "review_reason": r.review_reason, "review_note": r.review_note,
                      "label_source": r.label_source, "label_year": r.label_year, "osm_tag": r.osm_tag,
                      "selection_rank": r.selection_rank, "selection_method": r.selection_method, "manual_site": info_man.get(r.patch_id, ("", ""))[0],
                      "manual_exceptions": info_man.get(r.patch_id, ("", ""))[1],
                      "_s2_origen": s2o, "_mb_origen": mbo})
    plan = pd.DataFrame(filas)
    if not confirmar:
        return plan.drop(columns=["_s2_origen", "_mb_origen"]), faltantes
    if faltantes:
        raise FileNotFoundError(f"faltan {len(faltantes)} archivos en data/raw (p. ej. {faltantes[:3]}); copiá data/raw completo")
    for _, f in plan.iterrows():
        for origen, rel, h in ((f._s2_origen, f.file_s2, f.sha256_s2), (f._mb_origen, f.file_labels, f.sha256_labels)):
            d = dest / rel
            if d.exists():
                if sha256_file(d) != h:
                    raise FileExistsError(f"{d} existe con otro contenido; no se sobrescribe")
                continue
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(origen, d)
            if sha256_file(d) != h:
                raise IOError(f"{d}: el hash de la copia no coincide con el del manifiesto")
    indice = plan.drop(columns=["_s2_origen", "_mb_origen"])
    _escribir_si_igual(dest / "index.csv", indice.to_csv(index=False))
    _escribir_si_igual(dest / "DATASET_CARD.md", tarjeta_dataset(indice, cfg, config_hash, nombre))
    return indice, faltantes


def _escribir_si_igual(ruta, texto):
    ruta = Path(ruta)
    datos = texto.encode("utf-8")
    if ruta.exists():
        if ruta.read_bytes() != datos:
            raise FileExistsError(f"{ruta} existe con otro contenido; no se sobrescribe")
        return
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes(datos)


def distancias_config(cfg):
    """{(region, clase): km} de sampling.min_center_distance_km_overrides (para control_calidad_final)."""
    ov = cfg["sampling"].get("min_center_distance_km_overrides") or {}
    return {tuple(k.split("/")): float(v) for k, v in ov.items()}


def _fmt_cond(c):
    nombre = {"agua": "agua", "construido": "construido"}.get(c["var"], c["var"])
    partes = []
    if "min" in c:
        partes.append(f"{nombre} ≥ {str(c['min']).replace('.', ',')}")
    if "max" in c:
        partes.append(f"{nombre} ≤ {str(c['max']).replace('.', ',')}")
    return " y ".join(partes)


def _criterio_clase(cfg, clase):
    c = cfg["labels"]["classes"][clase]
    if c.get("label_kind") == "osm_worldcover":
        extra = f"; polígono OSM de origen ≥ {c['osm_min_side_m']} m de lado" if c.get("osm_min_side_m") else ""
        return "WorldCover en la huella exacta: " + " y ".join(_fmt_cond(x) for x in c["conditions"]) + extra
    h = c.get("homogeneity_threshold", cfg["labels"]["homogeneity_threshold_default"])
    return f"fracción de la clase en la huella ≥ {str(h).replace('.', ',')} (MapBiomas)"


def _fuente_clase(cfg, clase):
    c = cfg["labels"]["classes"][clase]
    if c.get("label_kind") == "osm_worldcover":
        return f"{c['label_source']} (año de la fracción: {c['label_year']})"
    return f"{cfg['labels']['source']} (2024)"


def tarjeta_dataset(indice, cfg, config_hash, nombre):
    """Ficha del dataset (determinista: sin fecha, para poder regenerarla identica). Se arma desde el indice y la config:
    fuentes y criterios por clase, excepciones declaradas, sitios manuales y limitaciones."""
    c = indice.groupby(["region_id", "class_name"]).size().unstack(0).fillna(0).astype(int)
    tabla = "| Clase | " + " | ".join(c.columns) + " |\n|---|" + "---|" * len(c.columns) + "\n" + "\n".join(
        f"| {k} | " + " | ".join(str(v) for v in row) + " |" for k, row in c.iterrows())
    im, lb = cfg["imagery"], cfg["labels"]
    clases = [k for k in lb["eurosat_class_order"] if k in set(indice.class_name)]
    nuevas = [k for k in clases if lb["classes"].get(k, {}).get("label_kind") == "osm_worldcover"]
    mapb = [k for k in clases if k not in nuevas]
    fuentes = "\n".join(f"| {k} | {_fuente_clase(cfg, k)} | {_criterio_clase(cfg, k)} |" for k in clases)
    ov = cfg["sampling"].get("quota_overrides") or {}
    escasez = ""
    for k, v in ov.items():
        rid, clase = k.split("/")
        n = int(((indice.region_id == rid) & (indice.class_name == clase)).sum())
        if n < v:
            escasez += f"- `{rid}` × {clase} tiene solo {n} parches (objetivo reconocido {v}): es todo lo disponible con el criterio.\n"
        else:
            escasez += (f"- `{rid}` × {clase}: cuota reconocida de {v} parches (la cuota general es "
                        f"{cfg['sampling']['target_accepted_per_class_per_region']}); se alcanzó.\n")
    sm = indice["selection_method"].astype(str) if "selection_method" in indice else pd.Series("", index=indice.index)
    man_df = indice[sm == "manual"]
    d_over = cfg["sampling"].get("min_center_distance_km_overrides") or {}
    tope_over = cfg["sampling"].get("province_cap_overrides") or {}
    cap_general = next((i.get("province_cap_per_class") for i in cfg["regions"]["items"] if i.get("province_cap_per_class")), None)
    excep = "".join(f"- Distancia mínima entre centros de `{k}`: {v} km (en lugar de {cfg['sampling']['min_center_distance_km']} km), "
                    f"por decisión del usuario; las huellas siguen sin solaparse.\n" for k, v in d_over.items())
    excep += "".join(f"- `{k}` sin tope provincial (el tope general es {cap_general} por provincia y clase en Litoral).\n"
                     for k, v in tope_over.items() if v is None)
    manual = ""
    if len(man_df):
        lst = "".join(f"  - `{r.patch_id}`: {r.manual_site}"
                      + (f" (excepción: {r.manual_exceptions})" if str(r.manual_exceptions) not in ("", "nan") else "") + "\n"
                      for r in man_df.itertuples())
        manual = (f"- **Sitios elegidos a mano:** {len(man_df)} parches (`selection_method = manual`; la fuente del sitio, p. ej. Google Maps, "
                  f"figura en `label_source`). No son una muestra aleatoria (sesgo de selección por elección humana); pasaron los mismos "
                  f"chequeos objetivos (región, WorldCover, tope provincial, solape) y la misma revisión humana; solo la distancia mínima "
                  f"admitió excepción declarada:\n{lst}")
    lim = []
    if nuevas:
        lim.append(f"- **Fuentes de etiqueta heterogéneas:** {', '.join(mapb)} usan MapBiomas (2024); {', '.join(nuevas)} usan OpenStreetMap "
                   f"(extracto de noviembre de 2026) para ubicar el candidato y ESA WorldCover v200 (**2021**) para medir las fracciones, mientras que "
                   f"las escenas Sentinel-2 son de 2024: hay desfase temporal entre etiqueta e imagen (más relevante donde cambian rápido el agua o la "
                   f"urbanización). `dominant_code` y `<id>_mb.tif` llevan códigos de la fuente de cada clase (leyenda MapBiomas o WorldCover: no mezclarlas).")
    if "SeaLake" in nuevas:
        lim.append("- **SeaLake:** corresponde a «Sea & Lake» de EuroSAT, pero aquí el mar abierto queda fuera de las regiones: son lagos, lagunas y "
                   "embalses (a veces someros o temporarios; hubo rechazos por «seco», orilla con tierra o vegetación flotante).")
    if "Industrial" in nuevas:
        ind = indice[indice.class_name == "Industrial"]
        rk = pd.to_numeric(ind["selection_rank"], errors="coerce") if "selection_rank" in ind else pd.Series(dtype=float)
        n_pil, n_lado, n_cob = int((rk <= 5).sum()), int(((rk >= 21) & (rk < 36)).sum()), int(((rk >= 36) & (rk < 900)).sum())
        lim.append("- **Industrial:** definición operativa (docs/REVISION_5_CLASES.md): estructuras industriales (naves, depósitos, playas) ocupan "
                   "aproximadamente la mitad del parche o más; un parque industrial con varias fábricas entra, una fábrica aislada dentro de un barrio no. "
                   "WorldCover «construido» no distingue vivienda de industria, por lo que los filtros se fueron ajustando tras revisar: "
                   f"{n_pil} parches del piloto (sin filtro de tamaño ni de cobertura), {n_lado} con polígono OSM `landuse=industrial` ≥ 300 m y {n_cob} de la "
                   "reserva incorporada al final, con polígono ≥ 300 m y cobertura OSM industrial ≥ 0,50 en la huella (umbrales derivados de revisiones "
                   "propias, n pequeño). Fue la clase con más rechazo en la revisión (aprox. un tercio).")
    if "Highway" in nuevas:
        lim.append("- **Highway:** autopistas OSM (`highway=motorway`); en Litoral casi todas están en Santa Fe y por eso esa combinación no tiene tope provincial.")
    if mapb:
        lim.append("- Las clases MapBiomas se definen según esa leyenda (p. ej. «bosque» incluye bosque abierto con 20–65 % de copas): algunos parches son "
                   "atípicos de la clase EuroSAT. Los marcados `ambiguous_label` y el código dominante permiten análisis de sensibilidad. La etiqueta de "
                   "MapBiomas es anual (2024).")
    limit = "\n".join(lim)
    return f"""# {nombre}

Conjunto **externo de evaluación** (no se usa para entrenar ni ajustar hiperparámetros) para medir la generalización
geográfica de una CNN entrenada con EuroSAT-MS. {len(indice)} parches de 64×64 píxeles a 10 m, 13 bandas Sentinel-2,
{len(clases)} de las 10 clases de EuroSAT.

## Contenido
{tabla}

`index.csv` lista cada parche (región, clase, `class_id`, coordenadas, provincia, estación, fecha y escena, código dominante de la
fuente, fracción de clase, marca `ambiguous_label`, fuente y año de la etiqueta, `selection_method`, sitio manual y excepciones, hashes).
`class_id` sigue el orden `{cfg['labels']['eurosat_class_order']}` (coincide con `label_map.json` de EuroSAT-MS, verificado el 2026-11-04).
Cada parche tiene `<id>.tif` (13 bandas `uint16`) y `<id>_mb.tif` (etiqueta de 1 banda, `uint8`; el sufijo es histórico: contiene
códigos MapBiomas o WorldCover según la clase). El modelo solo necesita el `.tif` de 13 bandas.

## Cómo se construyó
- Imágenes: `{im['collection']}`, un solo día por parche, bandas en el orden `{im['bands_eurosat_ms_order']}` (como EuroSAT-MS);
  bandas de 20/60 m llevadas a 10 m con `{im['resampling_bands']}`; grilla en el CRS nativo de la escena; valores `uint16` sin reescalar.
- Etiquetas y criterios por clase (etiqueta automática = candidata; cada parche fue revisado por una persona):

| Clase | Fuente | Criterio objetivo |
|---|---|---|
{fuentes}

- Regiones: `Buenos_Aires` (provincia de Buenos Aires + CABA) y `Litoral` (Chaco, Corrientes, Entre Ríos, Formosa, Misiones, Santa Fe), límites del IGN ({cfg['regions']['version']}).
- Selección: k-means balanceado, distancia mínima {cfg['sampling']['min_center_distance_km']} km entre parches de la misma clase, tope de 10 por provincia y clase en `Litoral`, estaciones balanceadas (DEF/MAM/JJA/SON), semilla {cfg['sampling']['random_seed']}; sin solape de huellas entre parches.
{excep}- Versiones: código `{PIPELINE_VERSION}`, configuración `{config_hash}`.

## Limitaciones
{escasez}{manual}{limit}
- La revisión humana la hizo una sola persona.
- La muestra sigue el soporte espacial de cada clase en su fuente: no es representativa del área de cada región ni de cada provincia.
- Un solo día por parche.
- Parches de distinta clase pueden estar a menos de {cfg['sampling']['min_center_distance_km']} km entre sí (no se superponen).
- Remuestreo: el paper de EuroSAT (sección IV.B) indica spline cúbico para llevar las bandas de 20/60 m a 10 m; aquí se usó bicubic de Earth Engine y esas bandas resultan ≈ 1,6 veces más nítidas que las de EuroSAT (ver docs/COMPATIBILIDAD_EUROSAT.md).
"""


def comparar_con_version(aceptados, ruta_index_previo):
    """Compara los aceptados actuales con el index.csv de una version anterior (p. ej. v3): que cada parche previo siga aceptado
    con los mismos hashes, clase y coordenadas. Devuelve dict con identicos, diferencias [(patch_id, motivo)] y nuevos (n)."""
    previo = pd.read_csv(ruta_index_previo)
    b = aceptados.drop_duplicates("patch_id").set_index("patch_id")
    difs, ok = [], 0
    for r in previo.itertuples():
        if r.patch_id not in b.index:
            difs.append((r.patch_id, "ya no esta aceptado en el manifiesto"))
            continue
        x = b.loc[r.patch_id]
        if x.sha256_s2 != r.sha256_s2 or x.sha256_label != r.sha256_labels:
            difs.append((r.patch_id, "hash distinto"))
        elif (x.class_name != r.class_name or abs(float(x.longitude) - float(r.longitude)) > 1e-9
              or abs(float(x.latitude) - float(r.latitude)) > 1e-9):
            difs.append((r.patch_id, "clase o coordenadas distintas"))
        else:
            ok += 1
    return {"previos": len(previo), "identicos": ok, "diferencias": difs, "nuevos": len(set(b.index) - set(previo.patch_id))}


def verificar_archivos(aceptados, raiz):
    """Solo lectura: existencia, hash (vs manifiesto), estructura (13 bandas uint16 64x64, CRS) y proporcion de pixeles en cero de
    cada GeoTIFF aceptado, mas la estructura de la etiqueta (1 banda uint8 64x64). Devuelve dict de listas de patch_id con problemas."""
    import rasterio
    raiz = Path(raiz)
    res = {"faltan": [], "hash_s2": [], "hash_etiqueta": [], "estructura": [], "muchos_ceros": [], "etiqueta_estructura": []}
    for r in aceptados.itertuples():
        s2, mb = raiz / r.raw_path, raiz / r.label_raster_path
        if not (s2.exists() and mb.exists()):
            res["faltan"].append(r.patch_id)
            continue
        if sha256_file(s2) != r.sha256_s2:
            res["hash_s2"].append(r.patch_id)
        if sha256_file(mb) != r.sha256_label:
            res["hash_etiqueta"].append(r.patch_id)
        with rasterio.open(s2) as s:
            if (s.count, s.width, s.height, s.dtypes[0]) != (13, 64, 64, "uint16") or str(s.crs) != str(r.crs):
                res["estructura"].append(r.patch_id)
            elif (s.read() == 0).all(axis=0).mean() > 0.05:
                res["muchos_ceros"].append(r.patch_id)
        with rasterio.open(mb) as s:
            if (s.count, s.width, s.height, s.dtypes[0]) != (1, 64, 64, "uint8"):
                res["etiqueta_estructura"].append(r.patch_id)
    res["ok"] = not any(res[k] for k in ("faltan", "hash_s2", "hash_etiqueta", "estructura", "muchos_ceros", "etiqueta_estructura"))
    return res
