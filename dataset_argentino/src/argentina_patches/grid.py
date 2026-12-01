"""Grilla del parche. Misma logica que grilla_utm() del notebook original (cell-15),
pero sin depender de Earth Engine para poder probarla localmente."""
from pyproj import Transformer

PATCH_PX = 64
RES_M = 10
# semidiagonal del cuadrado de 640 m: lo que debe distar un centro del borde regional
HALF_DIAG_M = PATCH_PX * RES_M * 2 ** 0.5 / 2


def utm_epsg(lon, lat):
    zona = int((lon + 180) // 6) + 1
    return (32700 if lat < 0 else 32600) + zona


def patch_grid(lon, lat, crs=None):
    """Devuelve (grid, esquinas_utm, crs). `crs` permite forzar el CRS (p. ej. el nativo de la escena).

    grid: dict para ee.data.computePixels. esquinas_utm: [(x, y)] x4 cerrado, sentido horario desde
    la esquina superior izquierda."""
    crs = crs or f"EPSG:{utm_epsg(lon, lat)}"
    x, y = Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform(lon, lat)
    lado = PATCH_PX * RES_M
    x0 = round(x / RES_M) * RES_M - lado / 2  # esquina superior izquierda
    y0 = round(y / RES_M) * RES_M + lado / 2
    grid = {
        "dimensions": {"width": PATCH_PX, "height": PATCH_PX},
        "affineTransform": {"scaleX": RES_M, "shearX": 0, "translateX": x0,
                            "shearY": 0, "scaleY": -RES_M, "translateY": y0},
        "crsCode": crs,
    }
    esquinas = [(x0, y0), (x0 + lado, y0), (x0 + lado, y0 - lado), (x0, y0 - lado), (x0, y0)]
    return grid, esquinas, crs


def patch_polygon_lonlat(lon, lat, crs=None):
    """Huella exacta del parche como lista de (lon, lat), para chequear 'dentro de la region'."""
    _, esquinas, crs = patch_grid(lon, lat, crs)
    t = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    return [t.transform(x, y) for x, y in esquinas]
