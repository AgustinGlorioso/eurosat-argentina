import json

import pandas as pd

from argentina_patches.reports import concentracion_escenas, diagnostico_opciones_escena


def test_diagnostico_opciones(tmp_path):
    (tmp_path / "a_x.json").write_text(json.dumps([
        {"s2_id": "1", "time": 0, "cloudy": 1.0, "valid": 1.0, "covers": True},
        {"s2_id": "2", "time": 0, "cloudy": 8.0, "valid": 0.5, "covers": True}]))
    r = diagnostico_opciones_escena(tmp_path)
    assert r["opciones"] == 2 and r["frac_valid_ge_0.99"] == 0.5 and r["corr_nubes_valid"] < 0
    assert diagnostico_opciones_escena(tmp_path / "vacio") == {"opciones": 0}


def test_concentracion():
    df = pd.DataFrame({"status": ["selected"] * 3 + ["rejected"], "region_id": "R", "class_name": "C",
                       "sentinel2_image_id": ["a", "a", "b", None],
                       "acquisition_date": ["2024-01-02", "2024-01-09", "2024-03-01", None]})
    r = concentracion_escenas(df)
    assert r["escenas_repetidas"] == {"a": 2} and r["por_mes"] == {"2024-01": 2, "2024-03": 1}
    assert r["por_combinacion"].loc[("R", "C")].to_dict() == {"nunique": 2, "size": 3}
