"""Compatibilidad entre EuroSAT-MS y el dataset argentino: formato, rangos, orden de bandas y remuestreo.

Solo lectura. Objetivo: separar un desajuste de PREPROCESAMIENTO (que invalidaria la comparacion) de un cambio
de DOMINIO geografico (lo que el experimento quiere medir). Ningun resultado de aqui debe usarse para ajustar el
dataset argentino a gusto del modelo: las estadisticas de normalizacion son siempre las de EuroSAT (train)."""
import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd

for _n in ("rasterio._env", "rasterio._err", "rasterio"):
    logging.getLogger(_n).setLevel(logging.CRITICAL)

BANDAS = ["B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8", "B9", "B10", "B11", "B12", "B8A"]
G10, G20, G60 = ["B2", "B3", "B4", "B8"], ["B5", "B6", "B7", "B8A", "B11", "B12"], ["B1", "B9", "B10"]
ATMOSFERICAS = ["B1", "B9", "B10"]
ORDEN_ESPECTRAL = ["B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8", "B8A", "B9", "B10", "B11", "B12"]


def _leer(rutas):
    import rasterio
    def _una(p):
        with rasterio.open(p) as s:
            return s.read()
    return np.stack([_una(p) for p in rutas]).astype(np.float32)


def cargar_eurosat(raiz, n_por_clase=150, seed=42, split="train"):
    """Muestra estratificada de EuroSAT-MS. Devuelve (X (n,13,64,64) float32, meta con class_name/class_id/archivo)."""
    raiz = Path(raiz)
    csv = pd.read_csv(raiz / f"{split}.csv")
    csv["class_name"] = csv.ClassName if "ClassName" in csv else csv.Filename.str.split("/").str[0]
    partes = [g.sample(min(n_por_clase, len(g)), random_state=seed) for _, g in csv.groupby("class_name")]
    meta = pd.concat(partes).reset_index(drop=True)
    meta = meta.rename(columns={"Label": "class_id", "Filename": "archivo"})[["archivo", "class_id", "class_name"]]
    X = _leer([raiz / f for f in meta.archivo])
    return X, meta


def cargar_argentina(dir_dataset):
    """Carga un dataset_argentina_vN (index.csv + GeoTIFF). Devuelve (X, meta)."""
    d = Path(dir_dataset)
    meta = pd.read_csv(d / "index.csv")
    return _leer([d / f for f in meta.file_s2]), meta


def etiquetas_eurosat(raiz):
    return json.loads((Path(raiz) / "label_map.json").read_text(encoding="utf-8"))


def resumen_bandas(X, bandas=BANDAS):
    px = X.transpose(1, 0, 2, 3).reshape(len(bandas), -1)
    return pd.DataFrame({"media": px.mean(1), "std": px.std(1), "p1": np.percentile(px, 1, axis=1),
                         "mediana": np.median(px, axis=1), "p99": np.percentile(px, 99, axis=1),
                         "min": px.min(1), "max": px.max(1), "frac_cero": (px == 0).mean(1)}, index=bandas)


def smd(Xa, Xe, bandas=BANDAS):
    """Diferencia estandarizada de medias (Argentina - EuroSAT) por banda, en desvios combinados."""
    ra, re = resumen_bandas(Xa, bandas), resumen_bandas(Xe, bandas)
    return (ra.media - re.media) / np.sqrt((ra["std"] ** 2 + re["std"] ** 2) / 2)


def mediana_por_parche(X, bandas=BANDAS):
    return pd.DataFrame(X.mean(axis=(2, 3)), columns=bandas)


def ndvi_por_parche(X, bandas=BANDAS):
    b8, b4 = X[:, bandas.index("B8")], X[:, bandas.index("B4")]
    return ((b8 - b4) / (b8 + b4 + 1e-6)).mean(axis=(1, 2))


def matriz_correlacion(X, paso=7):
    return np.corrcoef(X.transpose(1, 0, 2, 3).reshape(X.shape[1], -1)[:, ::paso])


def discrepancia_correlacion(X_ref, X, orden=None, bandas=BANDAS):
    """Media de |corr_ref - corr(X permutado)|. Con el orden correcto es mucho menor que con uno distinto."""
    orden = list(range(len(bandas))) if orden is None else [bandas.index(b) for b in orden]
    cr, c = matriz_correlacion(X_ref), matriz_correlacion(X)
    return float(np.abs(cr - c[np.ix_(orden, orden)]).mean())


def prueba_orden_bandas(X_ref, X, n_azar=200, seed=0, bandas=BANDAS):
    rng = np.random.default_rng(seed)
    azar = [discrepancia_correlacion(X_ref, X, [bandas[i] for i in rng.permutation(len(bandas))], bandas) for _ in range(n_azar)]
    return {"actual": discrepancia_correlacion(X_ref, X, None, bandas),
            "espectral_B8A_en_9": discrepancia_correlacion(X_ref, X, ORDEN_ESPECTRAL, bandas),
            "azar_media": float(np.mean(azar))}


def _laplaciano_abs(img):
    from scipy import ndimage
    return np.abs(ndimage.laplace(img)).mean()


def nitidez_relativa(X, grupo, bandas=BANDAS):
    """Mediana (sobre parches) de |Laplaciano| medio de las bandas del grupo, relativo a B8 (10 m)."""
    j8 = bandas.index("B8")
    out = []
    for k in range(len(X)):
        ref = _laplaciano_abs(X[k, j8]) + 1e-6
        out.append([_laplaciano_abs(X[k, bandas.index(b)]) / ref for b in grupo])
    return float(np.median(out))


def fraccion_bloques_iguales(X, grupo, k=2, bandas=BANDAS):
    """Fraccion de pixeles iguales al primero de su bloque kxk. ~1,0 con vecino mas cercano; ~1/k^2 si hay interpolacion."""
    v = []
    for b in grupo:
        a = X[:, bandas.index(b)]
        n = a.shape[-1] // k * k
        bl = a[:, :n, :n].reshape(len(a), n // k, k, n // k, k)
        v.append(float((bl == bl[:, :, :1, :, :1]).mean()))
    return float(np.mean(v))


def suavizar(X, grupo, sigma, bandas=BANDAS):
    """Copia de X con filtro gaussiano (px a 10 m) en las bandas del grupo. Solo para analisis de sensibilidad."""
    from scipy import ndimage
    Y = X.copy()
    if sigma > 0:
        for b in grupo:
            j = bandas.index(b)
            for k in range(len(Y)):
                Y[k, j] = ndimage.gaussian_filter(Y[k, j], sigma, mode="nearest")
    return Y


def sigma_para_igualar(X, objetivo, grupo, sigmas=(0, .2, .4, .5, .6, .7, .8, .9, 1.0, 1.2, 1.5), bandas=BANDAS):
    """El sigma (de la grilla) cuya nitidez relativa queda mas cerca de `objetivo`. Devuelve (sigma, tabla)."""
    filas = [(s, nitidez_relativa(suavizar(X, grupo, s, bandas), grupo, bandas)) for s in sigmas]
    t = pd.DataFrame(filas, columns=["sigma", "nitidez"])
    return float(t.loc[(t.nitidez - objetivo).abs().idxmin(), "sigma"]), t


def chequeos(Xe, Xa, meta_e, meta_a, label_map, orden_clases, tol_atm=0.15):
    """Lista de chequeos automaticos (OK / ATENCION). No es un veredicto cientifico: cada fila explica que mide."""
    comunes = set(meta_a.class_name)
    Xe = Xe[meta_e.class_name.isin(comunes).to_numpy()]  # comparar solo clases presentes en ambos conjuntos
    filas = []
    add = lambda nombre, ok, valor, nota: filas.append({"chequeo": nombre, "resultado": "OK" if ok else "ATENCION", "valor": valor, "que mide": nota})
    add("forma de los parches", Xe.shape[1:] == Xa.shape[1:] == (13, 64, 64), f"{Xe.shape[1:]} vs {Xa.shape[1:]}", "13 bandas, 64x64")
    mapa = {c: i for i, c in enumerate(orden_clases)}
    add("class_id = label_map de EuroSAT", mapa == label_map, "idénticos" if mapa == label_map else "distintos",
        "el orden de clases del config coincide con el del dataset de entrenamiento")
    add("class_id del indice argentino", (meta_a.class_id == meta_a.class_name.map(label_map)).all(), "", "cada parche lleva el id de su clase")
    pe, pa = mediana_por_parche(Xe), mediana_por_parche(Xa)
    for b in ATMOSFERICAS:
        me, ma = float(np.median(pe[b])), float(np.median(pa[b]))
        add(f"banda atmosférica {b}: mediana", abs(ma - me) / me <= tol_atm or b == "B9", f"EuroSAT {me:.0f} | Arg {ma:.0f}",
            "las bandas atmosféricas casi no dependen de la cobertura: si coinciden, misma escala y nivel L1C" + (" (B9 varía con la humedad)" if b == "B9" else ""))
    t = prueba_orden_bandas(Xe, Xa)
    add("orden de bandas (correlaciones)", t["actual"] < t["espectral_B8A_en_9"] and t["actual"] < 0.5 * t["azar_media"],
        f"actual {t['actual']:.3f} | B8A en 9: {t['espectral_B8A_en_9']:.3f} | azar {t['azar_media']:.3f}", "la estructura de correlación entre bandas es la de EuroSAT solo con el orden actual")
    add("remuestreo: no es vecino más cercano", fraccion_bloques_iguales(Xa, G20) < 0.5 and fraccion_bloques_iguales(Xe, G20) < 0.5,
        f"EuroSAT {fraccion_bloques_iguales(Xe, G20):.2f} | Arg {fraccion_bloques_iguales(Xa, G20):.2f}", "en ambos las bandas de 20 m están interpoladas")
    ne, na = nitidez_relativa(Xe, G20), nitidez_relativa(Xa, G20)
    add("remuestreo: nitidez de bandas de 20 m", 0.8 <= na / ne <= 1.25, f"EuroSAT {ne:.3f} | Arg {na:.3f} (x{na / ne:.2f})",
        "contenido de alta frecuencia relativo a B8; muy distinto sugiere otro método de interpolación")
    return pd.DataFrame(filas)
