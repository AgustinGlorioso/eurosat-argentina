"""Extraccion con descargas SIMULADAS (no prueba ee_ops.descargar_parche)."""
import json

import numpy as np
import pytest
from rasterio.io import MemoryFile
from rasterio.transform import Affine

from argentina_patches import PIPELINE_VERSION
from argentina_patches.config import load_config
from argentina_patches.extract import extraer, plan_descarga, resumen_plan, rutas_parche
from argentina_patches.grid import patch_grid
from argentina_patches.manifest import Manifest

CFG, HASH = load_config()


def tif_bytes(arr, grid):
    arr = arr.reshape((-1, 64, 64))
    g = grid["affineTransform"]
    with MemoryFile() as mem:
        with mem.open(driver="GTiff", width=64, height=64, count=arr.shape[0], dtype=arr.dtype, crs=grid["crsCode"],
                      transform=Affine(g["scaleX"], 0, g["translateX"], 0, g["scaleY"], g["translateY"])) as dst:
            dst.write(arr)
        return mem.read()


class Descargador:
    def __init__(self, falla_en=(), bandas=13, mb_valor=3):
        self.llamadas, self.falla_en, self.bandas, self.mb_valor = [], set(falla_en), bandas, mb_valor

    def __call__(self, lon, lat, s2_id):
        self.llamadas.append(s2_id)
        if s2_id in self.falla_en:
            raise RuntimeError("fallo simulado")
        grid, _, crs = patch_grid(lon, lat, "EPSG:32721")
        s2 = np.random.default_rng(0).integers(200, 3000, (self.bandas, 64, 64)).astype(np.uint16)
        mb = np.full((64, 64), self.mb_valor, dtype=np.uint8)
        return grid, crs, tif_bytes(s2, grid), tif_bytes(mb, grid)


def manifiesto(tmp_path, n=7, clase="Forest"):
    man = Manifest(tmp_path / "m.csv")
    for k in range(1, n + 1):
        man.upsert(f"Litoral_{clase}_{k:04d}", region_id="Litoral", class_name=clase, province_name="Misiones",
                   longitude=-55.9 + 0.3 * k, latitude=-27.4, sentinel2_image_id=f"S{k}", selection_rank=k,
                   is_reserve=k > 5, season="DEF", acquisition_date="2024-01-10", scene_cloud_percent=1.0,
                   mapbiomas_codes="[3, 4, 6]", status="selected")
    man.save()
    return man


def correr(man, tmp_path, desc, **kw):
    return extraer(man, CFG, HASH, desc, tmp_path / "raw", tmp_path, tmp_path / "log.jsonl", **kw)


def test_compuerta_cerrada_no_hace_nada(tmp_path):
    man, desc = manifiesto(tmp_path), Descargador()
    plan = correr(man, tmp_path, desc, confirmar=False)
    assert len(plan) == 5 and desc.llamadas == [] and not (tmp_path / "raw").exists()  # solo rank<=5, sin reserva
    assert plan.resultado.str.contains("NO ejecutado").all() and set(man.df.status) == {"selected"}
    r = resumen_plan(plan_descarga(man, tmp_path / "raw", 5))
    assert r["a_descargar"] == 5 and 0.5 < r["tamano_aprox_MB"] < 1.5 and r["llamadas_ee_aprox"] == 15


def test_descarga_completa_y_metadatos(tmp_path):
    man, desc = manifiesto(tmp_path), Descargador()
    correr(man, tmp_path, desc, confirmar=True)
    d = Manifest(tmp_path / "m.csv").df  # se guardo en disco
    ok = d[d.selection_rank <= 5]
    assert set(ok.status) == {"needs_review"} and set(d[d.selection_rank > 5].status) == {"selected"}
    f = ok.iloc[0]
    assert f.crs == "EPSG:32721" and f.width == 64 and f.height == 64 and f.attempts == 1
    assert len(f.sha256_s2) == 64 and f.class_fraction == 1.0 and f.dominant_code == 3
    assert json.loads(f.qc_flags)["avisos"] == [] and json.loads(f["transform"])[0] == 10
    assert (tmp_path / f.raw_path).exists() and (tmp_path / f.label_raster_path).exists()
    assert f.config_version == HASH and f.pipeline_version == PIPELINE_VERSION
    assert "extraccion_descargado" in (tmp_path / "log.jsonl").read_text()


def test_reanudacion_no_repite(tmp_path):
    man, desc = manifiesto(tmp_path), Descargador()
    correr(man, tmp_path, desc, confirmar=True)
    desc2 = Descargador()
    correr(Manifest(tmp_path / "m.csv"), tmp_path, desc2, confirmar=True)
    assert desc.llamadas and desc2.llamadas == []


def test_error_por_parche_no_frena_el_lote_y_se_reintenta(tmp_path):
    man, desc = manifiesto(tmp_path), Descargador(falla_en={"S3"})
    correr(man, tmp_path, desc, confirmar=True)
    d = man.df.set_index("patch_id")
    assert d.loc["Litoral_Forest_0003", "status"] == "error" and "fallo simulado" in d.loc["Litoral_Forest_0003", "error_message"]
    assert (d[d.selection_rank <= 5].drop(index="Litoral_Forest_0003").status == "needs_review").all()
    desc2 = Descargador()
    correr(man, tmp_path, desc2, confirmar=True)  # sin reintentar: no toca el error
    assert desc2.llamadas == []
    correr(man, tmp_path, desc2, confirmar=True, reintentar_errores=True)
    assert desc2.llamadas == ["S3"] and man.status("Litoral_Forest_0003") == "needs_review"
    assert man.row("Litoral_Forest_0003")["attempts"] == 2


def test_adopta_archivo_valido_existente(tmp_path):
    man = manifiesto(tmp_path, n=1)
    fila = man.row("Litoral_Forest_0001")
    _, _, b_s2, b_mb = Descargador()(fila["longitude"], fila["latitude"], "S1")
    s2p, mbp = rutas_parche(tmp_path / "raw", fila)
    s2p.parent.mkdir(parents=True)
    s2p.write_bytes(b_s2), mbp.write_bytes(b_mb)
    desc = Descargador()
    correr(man, tmp_path, desc, confirmar=True)
    assert desc.llamadas == [] and man.status("Litoral_Forest_0001") == "needs_review"


def test_archivo_existente_invalido_se_aparta_no_se_borra(tmp_path):
    man = manifiesto(tmp_path, n=1)
    fila = man.row("Litoral_Forest_0001")
    _, _, _, b_mb = Descargador()(fila["longitude"], fila["latitude"], "S1")
    _, _, malo, _ = Descargador(bandas=12)(fila["longitude"], fila["latitude"], "S1")
    s2p, mbp = rutas_parche(tmp_path / "raw", fila)
    s2p.parent.mkdir(parents=True)
    s2p.write_bytes(malo), mbp.write_bytes(b_mb)
    desc = Descargador()
    correr(man, tmp_path, desc, confirmar=True)
    assert desc.llamadas == ["S1"] and man.status("Litoral_Forest_0001") == "needs_review"
    assert list(s2p.parent.glob("*.bad_*"))  # el sospechoso quedo como evidencia


def test_tif_invalido_descargado_queda_en_error_con_evidencia(tmp_path):
    man, desc = manifiesto(tmp_path, n=1), Descargador(bandas=12)
    correr(man, tmp_path, desc, confirmar=True)
    assert man.status("Litoral_Forest_0001") == "error" and "tif_invalido" in man.row("Litoral_Forest_0001")["error_message"]
    assert list((tmp_path / "raw").rglob("*.bad_*"))


def test_avisos_no_rechazan_automaticamente(tmp_path):
    man, desc = manifiesto(tmp_path, n=1), Descargador(mb_valor=24)  # etiqueta urbana en un parche 'Forest'
    correr(man, tmp_path, desc, confirmar=True)
    f = man.row("Litoral_Forest_0001")
    assert f["status"] == "needs_review" and "fraccion_clase_bajo_umbral" in json.loads(f["qc_flags"])["avisos"]
    assert f["class_fraction"] == 0.0


def test_rank_max_y_reserva(tmp_path):
    man = manifiesto(tmp_path)
    assert len(plan_descarga(man, tmp_path / "raw", 3)) == 3
    assert len(plan_descarga(man, tmp_path / "raw", 7, incluir_reserva=True)) == 7
    with pytest.raises(Exception):
        plan_descarga(man, tmp_path / "raw", "x")
