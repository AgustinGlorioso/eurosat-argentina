"""Manifiesto central (una fila por parche) con estados, escritura atomica y log JSONL."""
import datetime
import json
import os
from pathlib import Path

import pandas as pd

COLUMNS = [
    "patch_id", "region_id", "province_code", "province_name", "class_name", "longitude", "latitude",
    "label_source", "label_year", "mapbiomas_codes", "label_codes", "osm_id", "osm_tag", "class_fraction", "dominant_code", "code_fractions",
    "selection_rank", "is_reserve", "selection_method", "target_season", "season", "season_reassigned",
    "sentinel2_collection", "sentinel2_image_id", "acquisition_date", "scene_cloud_percent",
    "pixel_valid_fraction", "crs", "transform", "width", "height", "band_names",
    "raw_path", "label_raster_path", "sha256_s2", "sha256_label",
    "status", "attempts", "qc_flags", "review_decision", "review_reason", "review_note", "reviewer", "review_date",
    "error_message", "pipeline_version", "config_version",
]

# SCHEMA.md define 6; se agregan 'selected' (elegido, sin descargar) y 'qc_failed' (descargado, falla QC automatico)
STATUSES = ["candidate", "selected", "downloaded", "qc_failed", "needs_review", "accepted", "rejected", "error", "superseded"]

TRANSITIONS = {
    "candidate": {"selected", "rejected"},
    "selected": {"downloaded", "error", "rejected", "superseded"},  # superseded: reemplazado por una reseleccion antes de descargarse
    "downloaded": {"qc_failed", "needs_review", "error"},
    "qc_failed": {"selected", "rejected"},  # 'selected' = reintento explicito
    "needs_review": {"accepted", "rejected"},
    "error": {"selected", "rejected"},  # reintento explicito
    "accepted": {"needs_review"},  # reabrir una decision de revision (queda registrada en review.csv)
    "rejected": {"needs_review"},
    "superseded": set(),  # terminal: queda como registro, no se descarga ni cuenta como rechazo de calidad
}


class Manifest:
    def __init__(self, path):
        self.path = Path(path)
        if self.path.exists():
            self.df = pd.read_csv(self.path, dtype={"province_code": str, "osm_id": str}).reindex(columns=COLUMNS)
        else:
            self.df = pd.DataFrame(columns=COLUMNS)

    def __contains__(self, patch_id):
        return patch_id in set(self.df["patch_id"])

    def row(self, patch_id):
        m = self.df[self.df["patch_id"] == patch_id]
        return None if m.empty else m.iloc[0].to_dict()

    def status(self, patch_id):
        r = self.row(patch_id)
        return None if r is None else r["status"]

    def upsert(self, patch_id, **campos):
        """Crea o actualiza una fila. Un cambio de status debe ser una transicion permitida."""
        desconocidos = set(campos) - set(COLUMNS)
        if desconocidos:
            raise KeyError(f"columnas desconocidas: {sorted(desconocidos)}")
        nuevo = campos.get("status")
        if nuevo is not None and nuevo not in STATUSES:
            raise ValueError(f"status invalido: {nuevo}")
        actual = self.status(patch_id)
        if actual is not None and nuevo is not None and nuevo != actual and nuevo not in TRANSITIONS[actual]:
            raise ValueError(f"{patch_id}: transicion {actual} -> {nuevo} no permitida")
        if actual is None:
            self.df = pd.concat([self.df, pd.DataFrame([{"patch_id": patch_id, **campos}]).reindex(columns=COLUMNS)],
                                ignore_index=True)
        else:
            i = self.df.index[self.df["patch_id"] == patch_id][0]
            for k, v in campos.items():
                if isinstance(v, (str, bool)) and self.df[k].dtype != object:
                    self.df[k] = self.df[k].astype(object)  # evita asignar texto/bool a una columna numerica
                self.df.loc[i, k] = v
        return self

    def pending(self, statuses=("selected",)):
        return self.df[self.df["status"].isin(statuses)]

    def save(self):
        """Escritura atomica: archivo temporal + os.replace; nunca deja un CSV a medias."""
        escribir_csv_atomico(self.df, self.path)

    def summary(self):
        """Conteo region x clase x estado."""
        if self.df.empty:
            return pd.DataFrame()
        return (self.df.groupby(["region_id", "class_name", "status"]).size()
                .unstack("status", fill_value=0))


def escribir_csv_atomico(df, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    df.to_csv(tmp, index=False)
    os.replace(tmp, path)


def log_event(path, **datos):
    """Una linea JSON por evento. No registrar credenciales ni tokens."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    datos = {"ts": datetime.datetime.now().isoformat(timespec="seconds"), **datos}
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(datos, ensure_ascii=False, default=str) + "\n")
