"""Control de calidad automatico de parches descargados. rasterio se importa solo donde hace falta."""
import numpy as np


def contar_codigos(mb, codigos_clase):
    """Fraccion de la clase, codigo dominante dentro de la clase y fraccion de cada codigo (todo el parche)."""
    vals, cnts = np.unique(mb, return_counts=True)
    frac = {int(v): float(c) / mb.size for v, c in zip(vals, cnts)}
    en_clase = {c: frac.get(c, 0.0) for c in codigos_clase}
    dominante = max(en_clase, key=en_clase.get) if any(en_clase.values()) else None
    return {"class_fraction": float(sum(en_clase.values())), "dominant_code": dominante, "code_fractions": frac}


def fracciones_desde_histograma(hist, codigos_clase):
    """Fracciones de clase a partir del histograma de codigos de una huella (conteos ponderados por area).

    El denominador es el TOTAL del histograma (con el sin-dato contado como codigo 0), no un numero fijo de
    pixeles: MapBiomas esta en EPSG:4326, donde un pixel de '30 m' mide menos de 30 m de ancho a latitudes
    medias (x cos(lat)), asi que una huella de 640 x 640 m contiene mas de 455 pixeles. Dividir por 455
    inflaba la fraccion en 1/cos(lat) (~1,1-1,25 en Argentina) y el tope en 1 la ocultaba."""
    h = {int(k): float(v) for k, v in (hist or {}).items()}
    total = sum(h.values())
    if total <= 0:
        return {"class_fraction": 0.0, "dominant_code": None, "code_fractions": {}}
    en = {c: h.get(c, 0.0) for c in codigos_clase}
    return {"class_fraction": sum(en.values()) / total,
            "dominant_code": max(en, key=en.get) if any(en.values()) else None,
            "code_fractions": {k: v / total for k, v in sorted(h.items())}}


def revisar_array_s2(arr, n_bandas=13):
    """arr: (bandas, alto, ancho). Devuelve dict de banderas; no decide, solo mide."""
    out = {"shape_ok": arr.ndim == 3 and arr.shape[0] == n_bandas and arr.shape[1:] == (64, 64),
           "dtype": str(arr.dtype), "dtype_ok": arr.dtype == np.uint16}
    if out["shape_ok"]:
        # 'sin dato' = pixel con las 13 bandas en 0 (un 0 aislado puede ser reflectancia recortada)
        out["frac_sin_dato"] = float((arr == 0).all(axis=0).mean())
        out["bandas_planas"] = [int(i) for i in range(arr.shape[0]) if arr[i].min() == arr[i].max()]
        out["frac_saturado"] = float((arr >= 65535).mean())
    return out


def revisar_tif(path, grid, n_bandas=13):
    """Compara un GeoTIFF descargado con la grilla pedida. Devuelve lista de problemas (vacia = ok)."""
    import rasterio
    problemas = []
    with rasterio.open(path) as src:
        if src.count != n_bandas:
            problemas.append(f"bandas={src.count}")
        if (src.width, src.height) != (grid["dimensions"]["width"], grid["dimensions"]["height"]):
            problemas.append(f"tamano={src.width}x{src.height}")
        t, g = src.transform, grid["affineTransform"]
        esperado = (g["scaleX"], g["translateX"], g["scaleY"], g["translateY"])
        if not np.allclose((t.a, t.c, t.e, t.f), esperado, atol=1e-6):
            problemas.append(f"transform={tuple(t)[:6]}")
        if src.crs is None or src.crs.to_string() != grid["crsCode"]:
            problemas.append(f"crs={src.crs}")
        if src.dtypes[0] != "uint16" and n_bandas == 13:
            problemas.append(f"dtype={src.dtypes[0]}")
    return problemas
