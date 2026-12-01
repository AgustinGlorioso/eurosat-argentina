import random

import pytest
import shapely

from argentina_patches.config import PROJECT_ROOT, load_config
from argentina_patches.grid import HALF_DIAG_M
from argentina_patches.regions import (RegionSet, _escribir_idempotente, construir_region,
                                       proyector_local)

CFG, _ = load_config()
RC = CFG["regions"]
RAW = PROJECT_ROOT / RC["raw_dir"]
pytestmark = pytest.mark.skipif(not (RAW / "Litoral.json").exists(), reason="faltan geometrias raw")


@pytest.fixture(scope="module")
def regiones():
    return {it["id"]: construir_region(it, RC) for it in RC["items"]}


@pytest.fixture(scope="module")
def rset(regiones):
    return RegionSet(list(regiones.values()))


def test_config_decisiones_vigentes():
    cl = CFG["labels"]["classes"]
    assert cl["Forest"]["mapbiomas_codes"] == [3, 4, 6]
    assert cl["HerbaceousVegetation"]["mapbiomas_codes"] == [11, 12, 63]
    assert cl["Pasture"]["mapbiomas_codes"] == [15]
    assert cl["AnnualCrop"]["mapbiomas_codes"] == [19] and cl["PermanentCrop"]["mapbiomas_codes"] == [36]
    assert cl["AnnualCrop"]["homogeneity_threshold"] == cl["PermanentCrop"]["homogeneity_threshold"] == 0.60
    assert all(cl[k]["homogeneity_threshold"] == 0.85 for k in ("Forest", "HerbaceousVegetation", "Pasture"))
    assert CFG["sampling"]["target_accepted_per_class_per_region"] == 20
    assert CFG["imagery"]["bands_eurosat_ms_order"][-1] == "B8A"
    assert CFG["imagery"]["resampling_bands"] == "bicubic" and CFG["imagery"]["resampling_labels"] == "nearest"


def test_provincias_esperadas(regiones):
    assert set(regiones["Litoral"]["provinces"]) == {"22", "18", "30", "34", "54", "82"}
    assert set(regiones["Buenos_Aires"]["provinces"]) == {"06", "02"}
    assert regiones["Buenos_Aires"]["pending_provinces"] == []


def test_regiones_disjuntas_y_separadas(regiones):
    a, b = regiones["Buenos_Aires"], regiones["Litoral"]
    assert shapely.area(a["geom_region"].intersection(b["geom_region"])) < 1e-9  # comparten solo frontera
    ida, _ = proyector_local(a["geom_region"].union(b["geom_region"]))
    assert ida(a["geom_sampling"]).distance(ida(b["geom_sampling"])) >= 2 * (HALF_DIAG_M + 20)


def test_muestreo_dentro_de_la_region_con_margen(regiones):
    for r in regiones.values():
        assert r["geom_region"].buffer(1e-9).covers(r["geom_sampling"])
        assert r["measured_margin_m"] >= HALF_DIAG_M + 20


@pytest.mark.parametrize("rid", ["Buenos_Aires", "Litoral"])
def test_parches_sobre_puntos_de_muestreo_quedan_dentro(regiones, rset, rid):
    g = regiones[rid]["geom_sampling"]
    rng, (x0, y0, x1, y1) = random.Random(42), g.bounds
    n = 0
    while n < 150:
        lon, lat = rng.uniform(x0, x1), rng.uniform(y0, y1)
        if g.covers(shapely.Point(lon, lat)):
            assert rset.patch_inside(rid, lon, lat)
            n += 1


@pytest.mark.parametrize("rid", ["Buenos_Aires", "Litoral"])
def test_parche_a_menos_de_100m_del_borde_se_rechaza(regiones, rset, rid):
    r = regiones[rid]
    ida, vuelta = proyector_local(r["geom_region"])
    region_m = ida(r["geom_region"])
    vertices = shapely.get_coordinates(region_m.boundary)[::max(1, len(shapely.get_coordinates(region_m.boundary)) // 200)]
    probados = 0
    for x, y in vertices:
        for dx, dy in ((100, 0), (-100, 0), (0, 100), (0, -100)):
            p = shapely.Point(x + dx, y + dy)
            if region_m.covers(p):  # punto dentro de la region pero a <= 100 m del borde
                q = vuelta(p)
                assert not rset.patch_inside(rid, q.x, q.y)
                probados += 1
    assert probados > 50


def test_parche_fuera_de_ambas_regiones(rset):
    assert not rset.patch_inside("Buenos_Aires", -56.2, -34.9)  # Montevideo (Uruguay)
    assert not rset.patch_inside("Litoral", -56.2, -34.9)


def test_asignacion_de_provincia(rset):
    assert rset.province_of("Litoral", -55.897, -27.367)[0] == "54"  # Posadas
    assert rset.province_of("Litoral", -60.65, -32.95)[0] == "82"  # Rosario
    assert rset.province_of("Buenos_Aires", -57.95, -34.92)[0] == "06"  # La Plata
    assert rset.province_of("Buenos_Aires", -58.3816, -34.6037)[0] == "02"  # Obelisco, CABA
    assert rset.province_of("Litoral", -57.95, -34.92) == (None, None)


def test_escritura_idempotente(tmp_path):
    f = tmp_path / "x.json"
    _escribir_idempotente(f, "a")
    _escribir_idempotente(f, "a")  # mismo contenido: no falla
    with pytest.raises(FileExistsError):
        _escribir_idempotente(f, "b")
    assert f.read_text() == "a"


def test_union_ba_caba_sin_huecos(regiones):
    r = regiones["Buenos_Aires"]
    # el area de la union debe ser ~ suma de las partes (sin solapes ni huecos grandes)
    assert abs(r["area_km2"] - r["sum_province_area_km2"]) < 5
    assert r["geom_region"].geom_type in ("Polygon", "MultiPolygon")
