import numpy as np
import rasterio
from rasterio.transform import Affine

from argentina_patches.grid import patch_grid
from argentina_patches.qc import contar_codigos, revisar_array_s2, revisar_tif


def test_codigos_y_dominante():
    mb = np.full((64, 64), 3, dtype=np.uint8)
    mb[:32] = 4
    mb[:6] = 24  # urbano fuera de la clase
    r = contar_codigos(mb, [3, 4, 6])
    assert abs(r["class_fraction"] - (1 - 6 * 64 / 4096)) < 1e-9
    assert r["dominant_code"] in (3, 4) and r["code_fractions"][24] == 6 * 64 / 4096


def test_array_s2():
    a = np.random.default_rng(0).integers(1, 4000, (13, 64, 64)).astype(np.uint16)
    a[:, :8, :] = 0  # franja sin dato
    r = revisar_array_s2(a)
    assert r["shape_ok"] and r["dtype_ok"] and abs(r["frac_sin_dato"] - 8 / 64) < 1e-9
    assert not revisar_array_s2(a.astype(np.float32))["dtype_ok"]
    assert not revisar_array_s2(a[:12])["shape_ok"]


def _escribir(path, grid, count=13, dtype="uint16"):
    g = grid["affineTransform"]
    with rasterio.open(path, "w", driver="GTiff", width=64, height=64, count=count, dtype=dtype,
                       crs=grid["crsCode"],
                       transform=Affine(g["scaleX"], 0, g["translateX"], 0, g["scaleY"], g["translateY"])) as dst:
        dst.write(np.ones((count, 64, 64), dtype=dtype))


def test_tif_correcto_y_defectuoso(tmp_path):
    grid, _, _ = patch_grid(-58.4, -34.6)
    ok, mal = tmp_path / "ok.tif", tmp_path / "mal.tif"
    _escribir(ok, grid)
    _escribir(mal, grid, count=12)
    assert revisar_tif(ok, grid) == []
    assert any("bandas" in p for p in revisar_tif(mal, grid))
    otro, _, _ = patch_grid(-58.5, -34.6)  # otra grilla: el transform debe delatar
    assert any("transform" in p for p in revisar_tif(ok, otro))
