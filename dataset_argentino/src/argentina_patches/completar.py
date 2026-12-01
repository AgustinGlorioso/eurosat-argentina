"""Completar las cuotas con la reserva (v12).

Tras revisar, cada combinacion region x clase puede quedar por debajo de su cuota. Aqui se calcula cuantos faltan, se
proponen los siguientes parches de la reserva (respetando tope provincial y sin solapar la huella de ningun parche vigente
de las 10 clases) y, solo con confirmacion, se cargan en el manifiesto con su escena (status 'selected'). Se puede repetir:
cada ronda de revision genera nuevos faltantes. No descarga imagenes.

Tambien prepara la reserva de Industrial con el filtro de cobertura OSM (decision A de la propuesta D): se exige
`osm_cover_industrial >= osm_min_cover` en el centro ORIGINAL del candidato (sin re-anclar).
"""
from collections import Counter
from pathlib import Path

import pandas as pd

from .config import tope_provincial
from .manifest import escribir_csv_atomico, log_event

EN_CURSO = ("selected", "downloaded", "needs_review", "error")     # ocupan un lugar de la cuota hasta resolverse
CLASES_NUEVAS = ("Highway", "Industrial", "Residential", "River", "SeaLake")


def cuota_combo(cfg, region_id, class_name):
    ov = cfg["sampling"].get("quota_overrides") or {}
    return int(ov.get(f"{region_id}/{class_name}", cfg["sampling"]["target_accepted_per_class_per_region"]))


def estado_cuotas(man_df, cfg, clases=None):
    """Una fila por region x clase: cuota, aceptados, en curso (selected/downloaded/needs_review/error), rechazados y faltan
    (= cuota - aceptados - en curso, nunca negativo)."""
    clases = list(clases or cfg["labels"]["eurosat_class_order"])
    filas = []
    for it in cfg["regions"]["items"]:
        for c in clases:
            d = man_df[(man_df.region_id == it["id"]) & (man_df.class_name == c)]
            acept = int((d.status == "accepted").sum())
            curso = int(d.status.isin(EN_CURSO).sum())
            cuota = cuota_combo(cfg, it["id"], c)
            filas.append({"region": it["id"], "clase": c, "cuota": cuota, "aceptados": acept, "en_curso": curso,
                          "rechazados": int((d.status == "rejected").sum()), "faltan": max(cuota - acept - curso, 0)})
    return pd.DataFrame(filas)


def _leer_seleccion(sel_dir, region_id, class_name):
    ruta = Path(sel_dir) / f"{region_id}__{class_name}.csv"
    if not ruta.exists():
        return None
    return pd.read_csv(ruta, dtype={"province_code": str, "osm_id": str})


def reserva_disponible(sel, man_df, cfg, region_id, class_name, n):
    """Hasta `n` parches de la reserva que se podrian cargar ahora (tope provincial + sin solape de huellas)."""
    from .pipeline import reserva_sin_solape
    if sel is None or n <= 0:
        return pd.DataFrame()
    return reserva_sin_solape(sel, man_df, n, tope_provincial(cfg, region_id, class_name), region_id, class_name)


def plan_reserva(man_df, cfg, sel_dir, clases=None):
    """Que se cargaria hoy desde la reserva (solo lectura). Una fila por combinacion con faltantes."""
    est = estado_cuotas(man_df, cfg, clases or CLASES_NUEVAS)
    filas = []
    for r in est[est.faltan > 0].itertuples():
        sel = _leer_seleccion(sel_dir, r.region, r.clase)
        propone = reserva_disponible(sel, man_df, cfg, r.region, r.clase, r.faltan)
        total = len(reserva_disponible(sel, man_df, cfg, r.region, r.clase, 10 ** 6))
        filas.append({"region": r.region, "clase": r.clase, "faltan": r.faltan, "se_cargarian": len(propone),
                      "reserva_utilizable": total, "sin_reserva": r.faltan - len(propone),
                      "ids": ", ".join(propone.patch_id) if len(propone) else ""})
    return pd.DataFrame(filas, columns=["region", "clase", "faltan", "se_cargarian", "reserva_utilizable", "sin_reserva", "ids"])


def cargar_reserva(man, cfg, config_hash, sel_dir, scene_dir, opciones_fn, log_path=None, clases=None, max_rondas=3):
    """Carga en el manifiesto (status 'selected', con escena) los parches de la reserva que faltan para las cuotas.
    Repite hasta `max_rondas` si algun parche queda sin escena valida (pasa a 'rejected', error_message no_valid_scene) y
    sigue faltando. Escribe el manifiesto tras cada parche (via asignar_escenas). Devuelve las filas cargadas."""
    from .pipeline import asignar_escenas
    cargados = []
    for ronda in range(1, max_rondas + 1):
        est = estado_cuotas(man.df, cfg, clases or CLASES_NUEVAS)
        hubo = False
        for r in est[est.faltan > 0].itertuples():
            sel = _leer_seleccion(sel_dir, r.region, r.clase)
            rep = reserva_disponible(sel, man.df, cfg, r.region, r.clase, r.faltan)
            if rep.empty:
                continue
            asignar_escenas(rep, cfg, config_hash, man, opciones_fn, Path(scene_dir), log_path, incluir_reserva=True)
            hubo = True
            for pid in rep.patch_id:
                estado = man.status(pid) if pid in man else None
                cargados.append({"ronda": ronda, "region": r.region, "clase": r.clase, "patch_id": pid, "estado": estado})
                if log_path:
                    log_event(log_path, evento="reserva_cargada", patch_id=pid, ronda=ronda, estado=estado)
        if not hubo:
            break
    return pd.DataFrame(cargados, columns=["ronda", "region", "clase", "patch_id", "estado"])


# ------------------------------------------------------------------ Industrial: reserva con filtro de cobertura OSM
def _clave(df):
    return list(zip(df.longitude.astype(float).round(6), df.latitude.astype(float).round(6)))


def seleccion_industrial_filtrada(cands, cover, cfg, region_id, man_df, n, rank_inicial, cobertura_min=None):
    """Nueva lista de reserva de Industrial: candidatos que ya pasaban (WorldCover, tamano de poligono, region) Y cuya
    cobertura OSM industrial en el centro ORIGINAL (`cover.cover_original`) es >= cobertura_min. Respeta 10 km a los parches
    vigentes (no rejected/superseded) y el tope provincial contando los vigentes. Todas quedan is_reserve=True.
    `cover`: tabla de reanchor/ con longitude, latitude (originales) y cover_original."""
    from .pipeline import seleccionar_combo
    cobertura_min = cfg["labels"]["classes"]["Industrial"]["reanchor"]["osm_min_cover"] if cobertura_min is None else cobertura_min
    mapa = dict(zip(_clave(cover), cover.cover_original))
    c = cands.copy()
    c["osm_cover_industrial"] = [mapa.get(k) for k in _clave(c)]
    c["passes"] = c.passes.astype(bool) & (c.osm_cover_industrial.fillna(-1.0) >= cobertura_min)
    todos = man_df[(man_df.class_name == "Industrial") & ~man_df.status.isin(["rejected", "superseded"])]
    ocupados = todos[["longitude", "latitude"]].astype(float)             # los 10 km rigen tambien entre regiones (config)
    cuenta = dict(Counter(todos[todos.region_id == region_id].province_code.astype(str)))   # el tope provincial, por region
    sel, _ = seleccionar_combo(c, region_id, "Industrial", cfg, ocupados, n_principales=n, n_reserva=0,
                               rank_inicial=rank_inicial, cuenta_previa=cuenta)
    sel["is_reserve"] = True
    return sel, int(c.passes.sum())


def preparar_reserva_industrial(cfg, man_df, sel_dir, cand_dir, reanchor_dir, holgura=5, ejecutar=False, rehacer=False):
    """Reemplaza la reserva SIN filtrar de Industrial por una filtrada por cobertura (la vieja se guarda en
    selection/backups/<region>__Industrial.pre_v12.csv; nunca se borra). Se conservan las filas ya vinculadas al manifiesto
    (principales rank <= 35). Idempotente: si ya existe el respaldo, no hace nada. Con ejecutar=False solo calcula.
    rehacer=True: vuelve a generar la reserva aunque ya exista el respaldo (p. ej. tras cambiar la distancia minima en la
    config); antes guarda el archivo vigente como pre_rehacer_<fecha>.csv. Las filas ya cargadas en el manifiesto se conservan."""
    sel_dir = Path(sel_dir)
    est = estado_cuotas(man_df, cfg, ["Industrial"])
    filas = []
    for it in cfg["regions"]["items"]:
        r = it["id"]
        ruta, respaldo = sel_dir / f"{r}__Industrial.csv", sel_dir / "backups" / f"{r}__Industrial.pre_v12.csv"
        if respaldo.exists() and not rehacer:
            filas.append({"region": r, "estado": "ya preparada", "nuevos": 0})
            continue
        viejo = _leer_seleccion(sel_dir, r, "Industrial")
        mantener = viejo[~viejo.is_reserve.astype(bool) | viejo.patch_id.isin(man_df.patch_id)]
        faltan = int(est[est.region == r].faltan.iloc[0])
        n = 2 * faltan + holgura
        cands = pd.read_csv(Path(cand_dir) / f"{r}__Industrial.csv", dtype={"province_code": str, "osm_id": str})
        cover = pd.read_csv(Path(reanchor_dir) / f"{r}__Industrial.csv")
        rank0 = int(pd.to_numeric(mantener["rank"]).max()) + 1
        nuevo, pasan = seleccion_industrial_filtrada(cands, cover, cfg, r, man_df, n, rank0)
        filas.append({"region": r, "estado": "preparada" if ejecutar else "solo calculada", "faltan": faltan, "pedidos": n,
                      "candidatos_que_pasan_con_cobertura": pasan, "nuevos": len(nuevo), "primer_id": nuevo.patch_id.iloc[0] if len(nuevo) else None,
                      "por_provincia": nuevo.province_name.value_counts().to_dict(),
                      "reserva_vieja_descartada": int(len(viejo) - len(mantener))})
        if ejecutar:
            import datetime
            respaldo.parent.mkdir(parents=True, exist_ok=True)
            destino = respaldo if not respaldo.exists() else respaldo.with_name(
                f"{r}__Industrial.pre_rehacer_{datetime.datetime.now():%Y%m%d_%H%M%S}.csv")
            escribir_csv_atomico(viejo, destino)
            escribir_csv_atomico(pd.concat([mantener, nuevo], ignore_index=True), ruta)
    return pd.DataFrame(filas)


# ------------------------------------------------------------------ una ronda completa: cargar reserva + descargar
def ronda(man, cfg, config_hash, sel_dir, scene_dir, raw_dir, raiz, opciones_fn, descargar_fn, log_path=None, clases=None,
          cargar=False, descargar=False, backup_dir=None, max_rondas=3):
    """Una ronda de reposicion: (1) calcula faltantes y el plan, (2) con cargar=True copia el manifiesto a backup_dir y carga
    los parches de la reserva (status 'selected' con escena), (3) con descargar=True descarga todos los 'selected' de las
    clases (incluida la reserva) y quedan 'needs_review'. Con ambas en False solo informa. Se puede llamar las veces que haga
    falta: no recarga lo ya cargado ni vuelve a descargar lo ya descargado. Devuelve un dict de tablas y contadores."""
    import datetime
    import shutil

    from . import extract
    clases = list(clases or CLASES_NUEVAS)
    out = {"estado_antes": estado_cuotas(man.df, cfg, clases), "plan_reserva": plan_reserva(man.df, cfg, sel_dir, clases)}
    out["cargados"] = pd.DataFrame(columns=["ronda", "region", "clase", "patch_id", "estado"])
    if cargar and len(out["plan_reserva"]) and int(out["plan_reserva"].se_cargarian.sum()) > 0:
        if backup_dir is not None and Path(man.path).exists():
            Path(backup_dir).mkdir(parents=True, exist_ok=True)
            out["copia_manifiesto"] = str(shutil.copy2(man.path, Path(backup_dir) / f"patch_manifest.pre_ronda_{datetime.datetime.now():%Y%m%d_%H%M%S}.csv"))
        out["cargados"] = cargar_reserva(man, cfg, config_hash, sel_dir, scene_dir, opciones_fn, log_path, clases, max_rondas)
    plan = extract.extraer(man, cfg, config_hash, None, raw_dir, raiz, log_path, rank_max=10 ** 6, clases=clases,
                           incluir_reserva=True, confirmar=False)
    out["plan_descarga"] = plan
    out["descarga"] = None
    if descargar and len(plan):
        out["descarga"] = extract.extraer(man, cfg, config_hash, descargar_fn, raw_dir, raiz, log_path, rank_max=10 ** 6,
                                          clases=clases, incluir_reserva=True, confirmar=True)
    out["estado_despues"] = estado_cuotas(man.df, cfg, clases)
    out["pendientes_revision"] = int(((man.df.status == "needs_review") & man.df.class_name.isin(clases)).sum())
    return out


def diagnostico_reserva(man_df, cfg, sel_dir, clases=None):
    """Por que una combinacion tiene (o no) reserva utilizable. Una fila por region x clase: reserva en el archivo de
    seleccion, ya cargadas en el manifiesto, bloqueadas por tope provincial, bloqueadas por solape de huella con un parche
    vigente (cada causa se cuenta por separado; una fila puede tener ambas) y utilizables hoy."""
    from collections import Counter

    from .reports import solapa_con
    est = estado_cuotas(man_df, cfg, clases or CLASES_NUEVAS).set_index(["region", "clase"])
    vig = man_df[~man_df.status.isin(["rejected", "superseded"])][["longitude", "latitude"]].astype(float)
    filas = []
    for (r, c), e in est.iterrows():
        sel = _leer_seleccion(sel_dir, r, c)
        if sel is None:
            filas.append({"region": r, "clase": c, "faltan": e.faltan, "reserva_en_archivo": None, "ya_cargadas": None,
                          "bloqueadas_por_tope": None, "bloqueadas_por_solape": None, "utilizables": 0, "nota": "sin archivo de seleccion"})
            continue
        res = sel[sel.is_reserve.astype(bool)]
        libres = res[~res.patch_id.isin(man_df.patch_id)]
        cap = tope_provincial(cfg, r, c)
        previos = man_df[(man_df.region_id == r) & (man_df.class_name == c)
                         & man_df.status.isin(["accepted", "needs_review", "selected", "downloaded"])]
        cuenta = Counter(previos.province_name)
        b_tope = int(sum(1 for p in libres.province_name if cap is not None and cuenta[p] >= cap))
        b_sol = int(sum(solapa_con(vig, float(lo), float(la)) for lo, la in zip(libres.longitude, libres.latitude)))
        util = len(reserva_disponible(sel, man_df, cfg, r, c, 10 ** 6))
        filas.append({"region": r, "clase": c, "faltan": e.faltan, "reserva_en_archivo": len(res), "ya_cargadas": len(res) - len(libres),
                      "bloqueadas_por_tope": b_tope, "bloqueadas_por_solape": b_sol, "utilizables": util, "nota": ""})
    return pd.DataFrame(filas)
