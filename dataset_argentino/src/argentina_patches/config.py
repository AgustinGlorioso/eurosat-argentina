import hashlib
import json
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = PROJECT_ROOT / "config" / "project.yaml"


def load_config(path=CONFIG_PATH):
    """Carga el YAML y devuelve (cfg, config_hash). El hash identifica la version exacta de la config."""
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    canon = json.dumps(cfg, sort_keys=True, ensure_ascii=False, default=str)
    return cfg, hashlib.sha256(canon.encode("utf-8")).hexdigest()[:12]


def tope_provincial(cfg, region_id, class_name):
    """Tope de parches por provincia para una combinacion region x clase: el de la region
    (province_cap_per_class), salvo que sampling.province_cap_overrides ('Region/Clase') lo cambie
    (null = sin tope). Devuelve None si no hay tope."""
    ov = cfg["sampling"].get("province_cap_overrides") or {}
    clave = f"{region_id}/{class_name}"
    if clave in ov:
        return ov[clave]
    return next(i for i in cfg["regions"]["items"] if i["id"] == region_id).get("province_cap_per_class")


def distancia_minima_km(cfg, region_id, class_name):
    """Distancia minima entre centros para una combinacion region x clase: sampling.min_center_distance_km, salvo que
    sampling.min_center_distance_km_overrides ('Region/Clase') indique otra (0 = no se exige distancia)."""
    ov = cfg["sampling"].get("min_center_distance_km_overrides") or {}
    return float(ov.get(f"{region_id}/{class_name}", cfg["sampling"]["min_center_distance_km"]))


def sha256_file(path, bloque=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(bloque):
            h.update(chunk)
    return h.hexdigest()
