"""Registro de la revision humana. review.csv es un historial append-only: cada decision conserva su fecha."""
import datetime
from pathlib import Path

import pandas as pd

from .config import tope_provincial

DECISIONES = ("accepted", "rejected", "doubtful")
# 'ambiguous_label': la etiqueta MapBiomas es coherente con lo visible segun su definicion de clase, pero el
# parche no es tipico de la clase EuroSAT (p. ej. bosque abierto con copas ralas). Se ACEPTA y queda marcado
# para el analisis de sensibilidad; no es un rechazo.
MOTIVOS_ACEPTADO = ("ok", "ambiguous_label")
COLUMNAS_REVIEW = ["patch_id", "decision", "reason", "note", "reviewer", "review_date"]


def registrar_revision(man, review_csv, patch_id, decision, motivo, nota, revisor, motivos_validos=None, ahora=None):
    """Guarda la decision en review.csv y la aplica al manifiesto.

    'doubtful' deja el parche en needs_review. Decidir sobre uno ya aceptado/rechazado lo reabre antes
    (la decision anterior sigue en el historial)."""
    if decision not in DECISIONES:
        raise ValueError(f"decision invalida: {decision}")
    if motivos_validos is not None and motivo not in motivos_validos:
        raise ValueError(f"motivo invalido: {motivo}")
    if not revisor:
        raise ValueError("falta el nombre del revisor")
    if decision == "accepted" and motivo not in MOTIVOS_ACEPTADO:
        raise ValueError(f"un parche aceptado lleva el motivo {' o '.join(repr(m) for m in MOTIVOS_ACEPTADO)}")
    if decision == "rejected" and motivo in MOTIVOS_ACEPTADO:
        raise ValueError("un parche rechazado necesita un motivo de rechazo (no 'ok' ni 'ambiguous_label')")
    actual = man.status(patch_id)
    if actual not in ("needs_review", "accepted", "rejected"):
        raise ValueError(f"{patch_id}: estado {actual}; solo se revisan parches descargados")
    fecha = (ahora or datetime.datetime.now()).isoformat(timespec="seconds")
    ruta = Path(review_csv)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([{"patch_id": patch_id, "decision": decision, "reason": motivo, "note": nota,
                   "reviewer": revisor, "review_date": fecha}], columns=COLUMNAS_REVIEW).to_csv(
        ruta, mode="a", header=not ruta.exists(), index=False)
    if actual in ("accepted", "rejected"):
        man.upsert(patch_id, status="needs_review")
    campos = dict(review_decision=decision, review_reason=motivo, review_note=nota, reviewer=revisor,
                  review_date=fecha)
    if decision != "doubtful":
        campos["status"] = decision
    man.upsert(patch_id, **campos)
    man.save()


def pendientes(man):
    """Parches por revisar (needs_review) ordenados region, clase, rank."""
    d = man.df[man.df.status == "needs_review"].copy()
    d["selection_rank"] = pd.to_numeric(d.selection_rank, errors="coerce")
    return d.sort_values(["region_id", "class_name", "selection_rank"]).reset_index(drop=True)


def resumen_revision(man):
    """Estado de revision por region x clase y motivos de rechazo."""
    d = man.df[man.df.status.isin(["needs_review", "accepted", "rejected"])]
    por_estado = d.groupby(["region_id", "class_name", "status"]).size().unstack("status", fill_value=0)
    motivos = d[d.status == "rejected"].groupby(["region_id", "class_name", "review_reason"]).size()
    return por_estado, motivos


def tasa_rechazo_por_nube(man, motivos_nube):
    """Fraccion de parches revisados (aceptados + rechazados) rechazados por nube/bruma/sombra.
    Insumo de la regla fijada: si supera el disparador, subir min_clear_score y repetir el piloto."""
    rev = man.df[man.df.status.isin(["accepted", "rejected"])]
    if rev.empty:
        return None
    return float(((rev.status == "rejected") & rev.review_reason.isin(motivos_nube)).sum() / len(rev))


def ambiguos_aceptados(man):
    """Parches aceptados marcados 'ambiguous_label', por region x clase x codigo dominante: la base del
    analisis de sensibilidad (resultados con y sin ellos)."""
    d = man.df[(man.df.status == "accepted") & (man.df.review_reason == "ambiguous_label")]
    return d.groupby(["region_id", "class_name", "dominant_code"]).size()


def estado_cuota(man, cuota, reserva_disponible=None, overrides=None):
    """Avance hacia la cuota por region x clase.

    aceptados / rechazados / por_revisar (descargados sin decidir) / por_descargar (seleccionados sin bajar);
    faltan = cuota - aceptados; necesita_reserva = lo que faltaria aun si todo lo en curso se aceptara.
    reserva_disponible: {(region, clase): n} de la lista de reserva aun no usada (opcional)."""
    d = man.df
    est = d.groupby(["region_id", "class_name", "status"]).size().unstack("status", fill_value=0)
    for col in ("accepted", "rejected", "needs_review", "selected"):
        if col not in est:
            est[col] = 0
    t = pd.DataFrame({"aceptados": est["accepted"], "rechazados": est["rejected"], "por_revisar": est["needs_review"],
                      "por_descargar": est["selected"]})
    ov = overrides or {}  # 'Region/Clase': objetivo distinto (p. ej. escasez reconocida)
    t["objetivo"] = [ov.get(f"{r}/{c}", cuota) for r, c in t.index]
    t["faltan"] = (t.objetivo - t.aceptados).clip(lower=0)
    t["necesita_reserva"] = (t.faltan - t.por_revisar - t.por_descargar).clip(lower=0)
    if reserva_disponible is not None:
        t["reserva_disponible"] = [reserva_disponible.get(i, 0) for i in t.index]
        t["reserva_insuficiente"] = t.necesita_reserva > t.reserva_disponible
    return t


def verificar_tope_provincia(man, cfg):
    """Aceptados por provincia y clase que superan province_cap_per_class de su region (devuelve las violaciones)."""
    a = man.df[man.df.status == "accepted"]
    c = a.groupby(["region_id", "class_name", "province_name"]).size().rename("aceptados").reset_index()
    c["tope"] = [tope_provincial(cfg, r, k) for r, k in zip(c.region_id, c.class_name)]   # incluye excepciones por clase
    return c[c.tope.notna() & (c.aceptados > c.tope)].reset_index(drop=True)


def excedentes_tope(man, cfg):
    """Para cada violacion del tope provincial, los parches ACEPTADOS a reabrir (rechazar con motivo
    'province_cap'): primero los que vinieron de la reserva y, entre ellos, los mas recientes. Devuelve
    {(region, clase, provincia): [patch_id, ...]}. No decide: solo sugiere."""
    out = {}
    a = man.df[man.df.status == "accepted"].copy()
    a["_res"] = a.is_reserve.astype(str).eq("True")
    for v in verificar_tope_provincia(man, cfg).itertuples():
        g = a[(a.region_id == v.region_id) & (a.class_name == v.class_name) & (a.province_name == v.province_name)]
        orden = g.sort_values(["_res", "review_date"], ascending=[False, False])
        out[(v.region_id, v.class_name, v.province_name)] = orden.patch_id.head(int(v.aceptados - v.tope)).tolist()
    return out
