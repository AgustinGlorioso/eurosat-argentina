import pytest

from argentina_patches.manifest import Manifest, log_event


def test_upsert_y_reanudacion(tmp_path):
    p = tmp_path / "m.csv"
    m = Manifest(p).upsert("Litoral_Forest_0001", region_id="Litoral", class_name="Forest", status="selected")
    m.save()
    m2 = Manifest(p)  # reabrir = reanudar
    assert "Litoral_Forest_0001" in m2 and m2.status("Litoral_Forest_0001") == "selected"
    assert len(m2.pending()) == 1
    m2.upsert("Litoral_Forest_0001", status="downloaded", attempts=1).save()
    assert Manifest(p).status("Litoral_Forest_0001") == "downloaded"
    assert len(Manifest(p).pending()) == 0  # ya descargado: no se vuelve a pedir


def test_transiciones_invalidas(tmp_path):
    m = Manifest(tmp_path / "m.csv").upsert("a", status="selected")
    with pytest.raises(ValueError):
        m.upsert("a", status="accepted")  # no se acepta sin descargar ni revisar
    m.upsert("a", status="downloaded").upsert("a", status="needs_review").upsert("a", status="accepted")
    with pytest.raises(ValueError):
        m.upsert("a", status="selected")  # accepted es terminal


def test_columna_desconocida_y_status_invalido(tmp_path):
    m = Manifest(tmp_path / "m.csv")
    with pytest.raises(KeyError):
        m.upsert("a", inventada=1)
    with pytest.raises(ValueError):
        m.upsert("a", status="ok")


def test_guardado_atomico_no_deja_tmp(tmp_path):
    m = Manifest(tmp_path / "sub" / "m.csv").upsert("a", status="selected")
    m.save()
    assert not list((tmp_path / "sub").glob("*.tmp"))


def test_codigo_de_provincia_conserva_ceros(tmp_path):
    m = Manifest(tmp_path / "m.csv").upsert("a", province_code="06", status="selected")
    m.save()
    assert Manifest(tmp_path / "m.csv").row("a")["province_code"] == "06"


def test_resumen_y_log(tmp_path):
    m = Manifest(tmp_path / "m.csv")
    m.upsert("a", region_id="Litoral", class_name="Forest", status="selected")
    m.upsert("b", region_id="Litoral", class_name="Forest", status="error")
    assert m.summary().loc[("Litoral", "Forest")].to_dict() == {"error": 1, "selected": 1}
    log_event(tmp_path / "l" / "run.jsonl", evento="x", patch_id="a")
    assert '"evento": "x"' in (tmp_path / "l" / "run.jsonl").read_text(encoding="utf-8")
