"""Orquestacion con funciones de Earth Engine falsas (no prueba ee_ops.py)."""
import datetime
import json

import numpy as np
import pandas as pd
import pytest

from argentina_patches.config import PROJECT_ROOT, load_config
from argentina_patches.manifest import Manifest
from argentina_patches.pipeline import (archivar_si_metodo_distinto, asignar_escenas, candidatos_combo,
                                        seleccionar_combo)
from argentina_patches.regions import RegionSet, construir_region
from argentina_patches.selection import haversine_km

CFG, HASH = load_config()
RC = CFG["regions"]
pytestmark = pytest.mark.skipif(not (PROJECT_ROOT / RC["raw_dir"] / "Litoral.json").exists(), reason="faltan raw")


@pytest.fixture(scope="module")
def rset():
    return RegionSet([construir_region(i, RC) for i in RC["items"]])


def falso_buscar(codigos, region_id, umbral, n, seed):
    rng = np.random.default_rng(seed)
    # puntos en Litoral (Corrientes/Misiones/Santa Fe) y algunos fuera (Uruguay)
    lon = np.r_[rng.uniform(-59.5, -54.5, 400), rng.uniform(-57, -56, 10)]
    lat = np.r_[rng.uniform(-30, -27.5, 400), rng.uniform(-34.5, -34, 10)]
    return pd.DataFrame({"longitude": lon, "latitude": lat})


def falso_medir(df, codigos):
    rng = np.random.default_rng(1)
    df = df.copy()
    df["class_fraction"] = rng.uniform(0.5, 1.0, len(df))
    df["dominant_code"] = codigos[0]
    df["code_fractions"] = json.dumps({str(codigos[0]): 0.9})
    return df


def test_candidatos_reanudable_y_motivos(rset, tmp_path):
    llamadas = []
    buscar = lambda *a: (llamadas.append(1), falso_buscar(*a))[1]  # noqa: E731
    df = candidatos_combo("Litoral", "Forest", CFG, rset, buscar, falso_medir, tmp_path)
    assert set(df.reject_reason) <= {"", "outside_region", "low_homogeneity"}
    assert (df.reject_reason == "outside_region").sum() >= 10
    assert df.loc[df.passes, "class_fraction"].ge(0.85).all()
    candidatos_combo("Litoral", "Forest", CFG, rset, buscar, falso_medir, tmp_path)
    assert len(llamadas) == 1  # segunda vez: se lee el CSV, no se consulta


def test_umbral_distinto_para_cultivos(rset, tmp_path):
    d = candidatos_combo("Litoral", "AnnualCrop", CFG, rset, falso_buscar, falso_medir, tmp_path)
    assert d.loc[d.passes, "class_fraction"].min() >= 0.60
    assert d.loc[d.passes, "class_fraction"].min() < 0.85  # efectivamente mas laxo


def test_seleccion_principal_y_reserva(rset, tmp_path):
    df = candidatos_combo("Litoral", "Forest", CFG, rset, falso_buscar, falso_medir, tmp_path)
    sel, _ = seleccionar_combo(df, "Litoral", "Forest", CFG)
    prin, res = sel[~sel.is_reserve], sel[sel.is_reserve]
    assert len(prin) == 20 and 0 < len(res) <= 20
    assert sel.patch_id.is_unique and sel.patch_id.iloc[0] == "Litoral_Forest_0001"
    assert list(sel["rank"]) == list(range(1, len(sel) + 1)) and not sel.is_reserve.iloc[:20].any()
    assert (sel.selection_method == "kmeans_balanced").all()
    assert prin.province_code.value_counts().max() <= 10 and res.province_code.value_counts().max() <= 10
    assert prin.target_season.value_counts().max() - prin.target_season.value_counts().min() <= 1
    for la, lo in zip(sel.latitude, sel.longitude):  # 10 km entre TODOS, principales y reserva
        d = haversine_km(la, lo, sel.latitude.to_numpy(), sel.longitude.to_numpy())
        assert np.sort(d)[1] >= 10


def test_ocupados_de_otra_region_se_respetan(rset, tmp_path):
    df = candidatos_combo("Litoral", "Forest", CFG, rset, falso_buscar, falso_medir, tmp_path)
    s1, _ = seleccionar_combo(df, "Litoral", "Forest", CFG)
    s2, _ = seleccionar_combo(df, "Litoral", "Forest", CFG, ocupados=s1[["longitude", "latitude"]])
    assert not set(zip(s1.longitude, s1.latitude)) & set(zip(s2.longitude, s2.latitude))


def _opciones(lon, lat):
    t = lambda m: int(datetime.datetime(2024, m, 10, tzinfo=datetime.timezone.utc).timestamp() * 1000)  # noqa: E731
    return [{"s2_id": f"S{m}", "time": t(m), "cloudy": 1.0, "valid": 1.0, "covers": True} for m in (1, 4, 7, 10)]


def test_asignar_escenas_reanuda_tope_y_reserva_a_demanda(rset, tmp_path):
    df = candidatos_combo("Litoral", "Forest", CFG, rset, falso_buscar, falso_medir, tmp_path / "c")
    sel, _ = seleccionar_combo(df, "Litoral", "Forest", CFG)
    n_prin = int((~sel.is_reserve).sum())
    man = Manifest(tmp_path / "m.csv")
    n_llam = []
    opc = lambda lo, la: (n_llam.append(1), _opciones(lo, la))[1]  # noqa: E731
    asignar_escenas(sel, CFG, HASH, man, opc, tmp_path / "cache", max_filas=5)  # corte simulado
    assert len(Manifest(tmp_path / "m.csv").df) == 5 and len(n_llam) == 5
    man2 = Manifest(tmp_path / "m.csv")  # reanudar
    asignar_escenas(sel, CFG, HASH, man2, opc, tmp_path / "cache")
    assert len(n_llam) == n_prin  # las 5 primeras no se repiten y la reserva no se consulta
    d = man2.df
    assert len(d) == n_prin and not d.is_reserve.astype(bool).any()
    assert (d.groupby("sentinel2_image_id").size() <= 2).all()  # tope por escena
    assert d.status.isin(["selected", "rejected"]).all()
    assert (d[d.status == "selected"].config_version == HASH).all()
    assert d.band_names.dropna().map(lambda s: json.loads(s)[-1]).eq("B8A").all()
    asignar_escenas(sel, CFG, HASH, man2, opc, tmp_path / "cache", incluir_reserva=True, max_filas=3)
    assert man2.df.is_reserve.astype(bool).sum() == 3  # la reserva entra solo a demanda


def test_sin_escena_valida_queda_registrado(rset, tmp_path):
    df = candidatos_combo("Litoral", "Forest", CFG, rset, falso_buscar, falso_medir, tmp_path / "c")
    sel, _ = seleccionar_combo(df, "Litoral", "Forest", CFG)
    man = Manifest(tmp_path / "m.csv")
    asignar_escenas(sel.head(3), CFG, HASH, man, lambda lo, la: [], tmp_path / "cache")
    assert (man.df.status == "rejected").all() and (man.df.error_message == "no_valid_scene").all()


def test_cache_de_escenas_no_se_reusa_con_otras_coordenadas(rset, tmp_path):
    df = candidatos_combo("Litoral", "Forest", CFG, rset, falso_buscar, falso_medir, tmp_path / "c")
    sel, _ = seleccionar_combo(df, "Litoral", "Forest", CFG)
    una = sel[~sel.is_reserve].head(1)
    llamadas = []
    opc = lambda lo, la: (llamadas.append((lo, la)), _opciones(lo, la))[1]  # noqa: E731
    asignar_escenas(una, CFG, HASH, Manifest(tmp_path / "m1.csv"), opc, tmp_path / "cache")
    otra = una.copy()
    otra["longitude"] = otra["longitude"] + 0.5  # mismo patch_id, otro punto
    asignar_escenas(otra, CFG, HASH, Manifest(tmp_path / "m2.csv"), opc, tmp_path / "cache")
    assert len(llamadas) == 2


def test_archivar_si_cambia_el_metodo(tmp_path):
    meta = tmp_path / "metadata"
    (meta / "selection").mkdir(parents=True)
    (meta / "scene_options").mkdir()
    pd.DataFrame({"patch_id": ["a"]}).to_csv(meta / "selection" / "R__C.csv", index=False)  # sin columna = maximin_v0
    Manifest(meta / "patch_manifest.csv").upsert("a", status="selected").save()
    assert archivar_si_metodo_distinto(meta, "kmeans_balanced", "T") == meta / "archive_maximin_v0_T"
    assert (meta / "archive_maximin_v0_T" / "selection" / "R__C.csv").exists()
    assert (meta / "archive_maximin_v0_T" / "patch_manifest.csv").exists()
    assert not (meta / "selection").exists()  # movido, nada borrado
    assert archivar_si_metodo_distinto(meta, "kmeans_balanced", "T2") is None  # nada mas que archivar


def test_no_archiva_si_hay_parches_descargados(tmp_path):
    meta = tmp_path / "metadata"
    (meta / "selection").mkdir(parents=True)
    pd.DataFrame({"patch_id": ["a"]}).to_csv(meta / "selection" / "R__C.csv", index=False)
    Manifest(meta / "patch_manifest.csv").upsert("a", status="selected").upsert("a", status="downloaded").save()
    with pytest.raises(RuntimeError):
        archivar_si_metodo_distinto(meta, "kmeans_balanced")
    assert (meta / "selection").exists()


def test_no_archiva_si_el_metodo_es_el_mismo(tmp_path):
    meta = tmp_path / "metadata"
    (meta / "selection").mkdir(parents=True)
    pd.DataFrame({"patch_id": ["a"], "selection_method": ["kmeans_balanced"]}).to_csv(
        meta / "selection" / "R__C.csv", index=False)
    assert archivar_si_metodo_distinto(meta, "kmeans_balanced") is None
