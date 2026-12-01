import datetime
import json

import numpy as np
import pandas as pd
import pytest

from argentina_patches.config import load_config
from argentina_patches.extract import extraer
from argentina_patches.manifest import Manifest
from argentina_patches.revision import pendientes, registrar_revision, resumen_revision, tasa_rechazo_por_nube
from argentina_patches.viewer import figura_revision, galeria_combo, leer_parche, mapa_puntos
from test_extract import Descargador, manifiesto

CFG, HASH = load_config()
MOTIVOS = CFG["review"]["reason_codes"]


@pytest.fixture
def listo(tmp_path):
    man = manifiesto(tmp_path, n=5)
    extraer(man, CFG, HASH, Descargador(), tmp_path / "raw", tmp_path, confirmar=True)
    return man


def rev(man, tmp_path, pid, dec, motivo="ok", ahora=None):
    registrar_revision(man, tmp_path / "review.csv", pid, dec, motivo, "n", "Agus", MOTIVOS, ahora)


def test_decisiones_con_fecha_propia_y_reapertura(listo, tmp_path):
    t1, t2 = datetime.datetime(2026, 11, 3, 10, 0), datetime.datetime(2026, 11, 4, 9, 30)
    rev(listo, tmp_path, "Litoral_Forest_0001", "accepted", "ok", t1)
    rev(listo, tmp_path, "Litoral_Forest_0002", "rejected", "cloud_haze", t2)
    h = pd.read_csv(tmp_path / "review.csv")
    assert list(h.review_date) == ["2026-11-03T10:00:00", "2026-11-04T09:30:00"]  # una fecha por decision
    assert listo.status("Litoral_Forest_0001") == "accepted" and listo.row("Litoral_Forest_0002")["review_reason"] == "cloud_haze"
    rev(listo, tmp_path, "Litoral_Forest_0001", "rejected", "mixed_cover")  # cambia de opinion
    h = pd.read_csv(tmp_path / "review.csv")
    assert len(h) == 3 and h.review_date.iloc[0] == "2026-11-03T10:00:00"  # el historial no se pisa
    assert Manifest(tmp_path / "m.csv").status("Litoral_Forest_0001") == "rejected"


def test_dudoso_sigue_pendiente_y_validaciones(listo, tmp_path):
    rev(listo, tmp_path, "Litoral_Forest_0003", "doubtful", "other")
    assert listo.status("Litoral_Forest_0003") == "needs_review" and len(pendientes(listo)) == 5
    with pytest.raises(ValueError):
        rev(listo, tmp_path, "Litoral_Forest_0003", "accepted", "inventado")
    with pytest.raises(ValueError):
        registrar_revision(listo, tmp_path / "review.csv", "Litoral_Forest_0003", "accepted", "ok", "", "", MOTIVOS)
    with pytest.raises(ValueError):
        rev(listo, tmp_path, "Litoral_Forest_0003", "quizas")


def test_coherencia_decision_motivo(listo, tmp_path):
    with pytest.raises(ValueError):
        rev(listo, tmp_path, "Litoral_Forest_0001", "accepted", "shadow")
    with pytest.raises(ValueError):
        rev(listo, tmp_path, "Litoral_Forest_0001", "rejected", "ok")


def test_no_se_revisa_lo_no_descargado(tmp_path):
    man = manifiesto(tmp_path, n=2)
    with pytest.raises(ValueError):
        rev(man, tmp_path, "Litoral_Forest_0001", "accepted")


def test_tasa_de_rechazo_por_nube_y_resumen(listo, tmp_path):
    assert tasa_rechazo_por_nube(listo, ["cloud_haze", "shadow"]) is None  # nada revisado
    for k, (dec, mot) in enumerate([("accepted", "ok"), ("accepted", "ok"), ("rejected", "cloud_haze"),
                                    ("rejected", "mixed_cover"), ("rejected", "shadow")], 1):
        rev(listo, tmp_path, f"Litoral_Forest_{k:04d}", dec, mot)
    assert tasa_rechazo_por_nube(listo, ["cloud_haze", "shadow"]) == pytest.approx(2 / 5)
    estados, motivos = resumen_revision(listo)
    assert estados.loc[("Litoral", "Forest")].to_dict() == {"accepted": 2, "rejected": 3}
    assert motivos.sum() == 3


def test_figuras_headless(listo, tmp_path):
    fila = listo.row("Litoral_Forest_0001")
    s2, mb = leer_parche(tmp_path, fila)
    assert s2.shape == (13, 64, 64) and mb.shape == (64, 64)
    bandas = CFG["imagery"]["bands_eurosat_ms_order"]
    fig = figura_revision(s2, mb, fila, bandas, [3, 4, 6], modo="Correccion bruma")
    assert len(fig.axes) >= 5  # 4 paneles + barra de color
    sel = listo.df[listo.df.status == "needs_review"]
    png = galeria_combo(sel, tmp_path, bandas, tmp_path / "out" / "g.png", "Litoral / Forest")
    assert png.exists() and png.stat().st_size > 5000
    gj = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": {
        "type": "Polygon", "coordinates": [[[-60, -30], [-54, -30], [-54, -26], [-60, -26], [-60, -30]]]}}]}
    (tmp_path / "L.geojson").write_text(json.dumps(gj))
    assert mapa_puntos({"Litoral": tmp_path / "L.geojson"}, sel, tmp_path / "out" / "m.png").exists()
