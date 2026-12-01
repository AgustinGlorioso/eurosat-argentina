"""Etiquetas por clase: una sola regla para decidir si un parche cumple, sea la fuente MapBiomas (histograma de codigos y
umbral de homogeneidad) o OSM + WorldCover (fracciones de agua / construido y condiciones por clase).

Sin dependencias de Earth Engine. Las 5 clases originales siguen usando qc.contar_codigos; las nuevas, WorldCover v200
(clase 80 = agua permanente, 50 = construido), con los criterios de config/project.yaml."""
import json

import numpy as np

from .qc import contar_codigos

METODO_FRACCION_WC = "wc_v200_huella_v1"       # fraccion medida sobre la huella exacta 64x64 (reduceRegions o raster)

# Paleta oficial de ESA WorldCover (clase -> color) y nombres; verificar contra el catalogo de Earth Engine al publicar.
WC_PALETA = {10: "#006400", 20: "#ffbb22", 30: "#ffff4c", 40: "#f096ff", 50: "#fa0000", 60: "#b4b4b4",
             70: "#f0f0f0", 80: "#0064c8", 90: "#0096a0", 95: "#00cf75", 100: "#fae6a0"}
WC_NOMBRES = {10: "Tree cover", 20: "Shrubland", 30: "Grassland", 40: "Cropland", 50: "Built-up", 60: "Bare / sparse",
              70: "Snow and ice", 80: "Permanent water", 90: "Herbaceous wetland", 95: "Mangroves", 100: "Moss and lichen"}


def es_worldcover(clase_cfg):
    return clase_cfg.get("label_kind") == "osm_worldcover"


def codigos_worldcover(cfg):
    """{'agua': [80], 'construido': [50]} desde la config."""
    return {k: list(v) for k, v in cfg["labels"]["worldcover"]["codes"].items()}


def info_etiqueta(cfg, class_name):
    """(label_source, label_year, label_codes JSON, mapbiomas_codes JSON o None) para el manifiesto."""
    c = cfg["labels"]["classes"][class_name]
    if es_worldcover(c):
        return c["label_source"], int(c["label_year"]), json.dumps(codigos_worldcover(cfg)), None
    cod = json.dumps(c["mapbiomas_codes"])
    return cfg["labels"]["source"], 2024, cod, cod


def cumple_condiciones(condiciones, fracciones):
    """True si todas las condiciones {var, min?, max?} se cumplen (min y max inclusivos). Falta de dato = no cumple."""
    for c in condiciones:
        v = fracciones.get(c["var"])
        if v is None or (isinstance(v, float) and np.isnan(v)):
            return False
        if "min" in c and v < c["min"]:
            return False
        if "max" in c and v > c["max"]:
            return False
    return True


def fracciones_worldcover(raster, codigos):
    """Fraccion de pixeles de cada variable (agua, construido) en un raster 2D de clases WorldCover."""
    raster = np.asarray(raster)
    return {k: float(np.isin(raster, v).mean()) for k, v in codigos.items()}


def evaluar_etiqueta(cfg, class_name, raster):
    """Evalua un raster de etiqueta descargado (64x64) contra la regla de su clase.

    Devuelve {class_fraction, dominant_code, code_fractions (dict), cumple, fracciones, motivo}. Para MapBiomas,
    class_fraction >= homogeneity_threshold; para WorldCover, todas las condiciones de la clase."""
    c = cfg["labels"]["classes"][class_name]
    if es_worldcover(c):
        cod = codigos_worldcover(cfg)
        fr = fracciones_worldcover(raster, cod)
        vals, cnts = np.unique(np.asarray(raster), return_counts=True)
        code_fr = {int(v): float(n) / np.asarray(raster).size for v, n in zip(vals, cnts)}
        var = c["fraction_var"]
        en_var = {k: code_fr.get(k, 0.0) for k in cod[var]}
        dom = max(en_var, key=en_var.get) if any(en_var.values()) else None
        cumple = cumple_condiciones(c["conditions"], fr)
        return {"class_fraction": fr[var], "dominant_code": dom, "code_fractions": code_fr, "cumple": cumple,
                "fracciones": fr, "motivo": "" if cumple else "criterio_no_cumplido"}
    r = contar_codigos(raster, c["mapbiomas_codes"])
    cumple = r["class_fraction"] >= c["homogeneity_threshold"]
    return {**r, "cumple": bool(cumple), "fracciones": {"clase": r["class_fraction"]},
            "motivo": "" if cumple else "fraccion_clase_bajo_umbral"}


def candidato_wc(cfg, class_name, agua, construido):
    """Para un candidato medido con reduceRegions (agua, construido): (class_fraction, dominant_code, code_fractions
    JSON, passes). El JSON usa los codigos WorldCover medidos ('80' = agua, '50' = construido)."""
    c = cfg["labels"]["classes"][class_name]
    cod = codigos_worldcover(cfg)
    fr = {"agua": agua, "construido": construido}
    var = c["fraction_var"]
    dom = cod[var][0] if (fr[var] is not None and not np.isnan(fr[var]) and fr[var] > 0) else None
    code_fr = {str(cod["agua"][0]): None if agua is None or np.isnan(agua) else round(float(agua), 4),
               str(cod["construido"][0]): None if construido is None or np.isnan(construido) else round(float(construido), 4)}
    return (fr[var], dom, json.dumps(code_fr), cumple_condiciones(c["conditions"], fr))


def paleta_etiqueta(clase_cfg):
    """(paleta {codigo: color}, nombres {codigo: nombre}) de WorldCover, o None para MapBiomas (el visor usa la suya)."""
    return (WC_PALETA, WC_NOMBRES) if es_worldcover(clase_cfg) else None
