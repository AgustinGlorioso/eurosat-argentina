"""Construye las geometrias de muestreo de regions_v1 a partir de geometries/raw. Sin Earth Engine."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from argentina_patches.config import load_config
from argentina_patches.regions import construir_region, escribir_salidas


def main():
    cfg, cfg_hash = load_config()
    rc = cfg["regions"]
    regiones = [construir_region(it, rc) for it in rc["items"]]
    for r in regiones:
        print(f"{r['id']}: {r['area_km2']} km2, muestreo {r['sampling_area_km2']} km2, "
              f"vertices {r['vertices_region']} -> {r['vertices_sampling']}, margen {r['measured_margin_m']} m, "
              f"provincias {list(r['provinces'].values())}, pendientes {r['pending_provinces']}")
    print("manifiesto:", escribir_salidas(regiones, rc, rc["version"]), "config", cfg_hash)


if __name__ == "__main__":
    main()
