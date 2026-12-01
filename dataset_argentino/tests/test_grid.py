from pyproj import Geod, Transformer

from argentina_patches.grid import HALF_DIAG_M, patch_grid, patch_polygon_lonlat, utm_epsg


def test_zona_utm_argentina():
    assert utm_epsg(-55.9, -27.4) == 32721  # Misiones
    assert utm_epsg(-58.4, -34.6) == 32721  # Buenos Aires
    assert utm_epsg(-63.0, -26.0) == 32720


def test_grilla_64x64_a_10m_alineada():
    grid, esq, crs = patch_grid(-58.4, -34.6)
    t = grid["affineTransform"]
    assert grid["dimensions"] == {"width": 64, "height": 64}
    assert t["scaleX"] == 10 and t["scaleY"] == -10
    assert t["translateX"] % 10 == 0 and t["translateY"] % 10 == 0
    assert esq[1][0] - esq[0][0] == 640 and esq[0][1] - esq[2][1] == 640
    assert crs == grid["crsCode"] == "EPSG:32721"


def test_centro_cerca_del_punto_pedido():
    lon, lat = -58.4, -34.6
    grid, esq, crs = patch_grid(lon, lat)
    x, y = Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform(lon, lat)
    cx, cy = (esq[0][0] + esq[2][0]) / 2, (esq[0][1] + esq[2][1]) / 2
    assert abs(cx - x) <= 5 and abs(cy - y) <= 5  # redondeo a la grilla de 10 m


def test_lado_geodesico_640m():
    pts = patch_polygon_lonlat(-55.9, -27.4)
    g = Geod(ellps="WGS84")
    for (a, b) in zip(pts[:-1], pts[1:]):
        d = g.inv(a[0], a[1], b[0], b[1])[2]
        assert 638 < d < 642  # factor de escala UTM < 0.1 % lejos del meridiano central


def test_semidiagonal():
    assert abs(HALF_DIAG_M - 452.55) < 0.01


def test_crs_forzado():
    grid, _, crs = patch_grid(-58.4, -34.6, crs="EPSG:32720")
    assert crs == "EPSG:32720" and grid["crsCode"] == "EPSG:32720"
