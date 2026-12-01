"""Figuras para la revision humana: visor por parche, galeria por region x clase y mapa de puntos.

Solo visualizacion: los realces de contraste NO modifican los datos."""
import json
import logging
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd
import rasterio
from matplotlib.colors import ListedColormap

for _n in ("rasterio._env", "rasterio._err", "rasterio"):
    logging.getLogger(_n).setLevel(logging.CRITICAL)  # aviso inocuo de GDAL con los GeoTIFF de EE

# Colores de la paleta oficial de MapBiomas (docs/MapBiomas-Legend-Codigos.pdf); 0 = sin dato
PALETA = {0: "#000000", 3: "#1f8d49", 4: "#7dc975", 6: "#007785", 9: "#7a6c00", 11: "#519799", 12: "#d6bc74",
          15: "#edde8e", 18: "#E974ED", 19: "#C27BA0", 21: "#ffefc3", 24: "#d4271e", 25: "#db4d4f",
          27: "#ffffff", 33: "#2532e4", 34: "#93dfe6", 36: "#d082de", 63: "#C7E0AB", 66: "#a89358",
          73: "#6fc179", 77: "#86b074"}


def leer_parche(raiz, fila):
    """(s2 float32 (13,64,64), etiquetas uint8 (64,64)) del parche descargado."""
    with rasterio.open(Path(raiz) / fila["raw_path"]) as src:
        s2 = src.read().astype(np.float32)
    with rasterio.open(Path(raiz) / fila["label_raster_path"]) as src:
        mb = src.read(1)
    return s2, mb


def compuesto(s2, bandas, nombres, modo="Fijo 0-3000", gamma=1.3):
    x = np.stack([s2[bandas.index(n)] for n in nombres], axis=-1)
    if modo == "Correccion bruma":  # resta del valor mas oscuro de cada canal
        x = x - np.percentile(x, 1, axis=(0, 1))
        lo, hi = 0, np.percentile(x, 99)
    elif modo == "Por canal":
        lo, hi = np.percentile(x, 2, axis=(0, 1)), np.percentile(x, 98, axis=(0, 1))
    else:
        lo, hi = 0, 3000
    return np.clip((x - lo) / (hi - lo + 1e-6), 0, 1) ** (1 / gamma)


def es_worldcover_fila(fila):
    """Las filas OSM + WorldCover no tienen mapbiomas_codes (solo label_codes)."""
    return pd.isna(fila.get("mapbiomas_codes"))


def codigos_y_paleta(fila):
    """(codigos de la clase para el contorno, paleta, nombre de la fuente) segun la fuente de etiqueta de la fila."""
    if es_worldcover_fila(fila):
        from .labels import WC_PALETA
        return [80, 50], {0: "#000000", **WC_PALETA}, "WorldCover"
    return json.loads(fila["mapbiomas_codes"]), PALETA, "MapBiomas"


def mapa_etiquetas(ax, mb, codigos_clase, paleta=None):
    """Raster de etiquetas con la paleta de la fuente (MapBiomas por defecto); borde grueso sobre pixeles de la clase."""
    paleta = paleta or PALETA
    cods = sorted(set(np.unique(mb).tolist()) | {0})
    idx = {c: i for i, c in enumerate(cods)}
    ax.imshow(np.vectorize(idx.get)(mb), cmap=ListedColormap([paleta.get(c, "#888888") for c in cods]),
              vmin=0, vmax=max(len(cods) - 1, 1), interpolation="nearest")
    en = np.isin(mb, codigos_clase)
    ax.contour(en.astype(float), levels=[0.5], colors="k", linewidths=0.8)
    cnt = {c: (mb == c).mean() for c in cods if (mb == c).any()}
    ax.set_xlabel(" ".join(f"{c}:{v:.0%}" for c, v in sorted(cnt.items(), key=lambda kv: -kv[1])[:4]), fontsize=8)


def figura_revision(s2, mb, fila, bandas, codigos_clase=None, modo="Fijo 0-3000", gamma=1.3, contexto=None, cfg=None):
    """Figura del visor: RGB, falso color IR, NDVI, etiquetas y (opcional) contexto de alta resolucion.

    Con una fila OSM + WorldCover muestra la paleta WorldCover, las fracciones de agua y construido y, si se pasa `cfg`,
    si cumple el criterio de la clase y su etiqueta de OSM."""
    cods, paleta, fuente = codigos_y_paleta(fila)
    wc = fuente == "WorldCover"
    if wc and cfg is not None:
        from . import labels as _lb
        clase_cfg = cfg["labels"]["classes"][fila["class_name"]]
        cods = _lb.codigos_worldcover(cfg)[clase_cfg["fraction_var"]]
    if codigos_clase is None:
        codigos_clase = cods
    import matplotlib.pyplot as plt
    n = 5 if contexto is not None else 4
    fig, axs = plt.subplots(1, n, figsize=(4.2 * n, 4.8))
    axs[0].imshow(compuesto(s2, bandas, ["B4", "B3", "B2"], modo, gamma), interpolation="nearest")
    axs[0].set_title("RGB (B4-B3-B2)")
    axs[1].imshow(compuesto(s2, bandas, ["B8", "B4", "B3"], modo, gamma), interpolation="nearest")
    axs[1].set_title("Falso color IR (B8-B4-B3)")
    b8, b4 = s2[bandas.index("B8")], s2[bandas.index("B4")]
    ndvi = (b8 - b4) / (b8 + b4 + 1e-6)
    im = axs[2].imshow(ndvi, cmap="RdYlGn", vmin=-0.2, vmax=0.9, interpolation="nearest")
    axs[2].set_title(f"NDVI (media {ndvi.mean():.2f})")
    fig.colorbar(im, ax=axs[2], fraction=0.046, pad=0.04)
    mapa_etiquetas(axs[3], mb, codigos_clase, paleta)
    if wc:
        texto = f"WorldCover: agua {np.isin(mb, [80]).mean():.0%} · construido {np.isin(mb, [50]).mean():.0%}"
        if cfg is not None:
            ev = _lb.evaluar_etiqueta(cfg, fila["class_name"], mb)
            texto += "\ncumple el criterio" if ev["cumple"] else "\nNO cumple el criterio"
        axs[3].set_title(texto, fontsize=9)
    else:
        axs[3].set_title(f"MapBiomas: {np.isin(mb, codigos_clase).mean():.0%} {fila['class_name']}")
    if contexto is not None:
        img, ext, borde = contexto
        axs[4].imshow(img, extent=ext)
        axs[4].plot(*zip(*borde), color="yellow", lw=2)
        axs[4].set_title("Contexto Esri (otra fecha)")
    for ax in axs:
        ax.set_xticks([]), ax.set_yticks([])
    osm = f" | OSM {fila.get('osm_tag')} #{fila.get('osm_id')}" if wc else ""
    fig.suptitle(f"{fila['patch_id']} | {fila['province_name']} | {fila['season']} {fila['acquisition_date']} | "
                 f"nubes escena {float(fila['scene_cloud_percent']):.1f}%{osm}", fontsize=10)
    fig.tight_layout()
    return fig


def imagen_contexto(lon, lat, crs, margen_m=800):
    """Imagen Esri World Imagery alrededor del parche (requiere red y contextily). NO PROBADO fuera de Colab."""
    import contextily as ctx
    from pyproj import Transformer
    from .grid import patch_grid
    _, esq, crs = patch_grid(lon, lat, crs)
    a = Transformer.from_crs(crs, "EPSG:3857", always_xy=True)
    borde = [a.transform(x, y) for x, y in esq]
    cx, cy = a.transform((esq[0][0] + esq[2][0]) / 2, (esq[0][1] + esq[2][1]) / 2)
    m = (320 + margen_m) / np.cos(np.radians(lat))
    img, ext = ctx.bounds2img(cx - m, cy - m, cx + m, cy + m, zoom=16, source=ctx.providers.Esri.WorldImagery)
    return img, ext, borde


def galeria_combo(df, raiz, bandas, salida, titulo=""):
    """Hoja de contactos de una region x clase: fila 1 RGB, fila 2 etiquetas. Devuelve la ruta del PNG."""
    import matplotlib.pyplot as plt
    n = max(len(df), 1)
    fig, axs = plt.subplots(2, n, figsize=(3.0 * n, 6.6), squeeze=False)
    for j, (_, f) in enumerate(df.iterrows()):
        s2, mb = leer_parche(raiz, f)
        axs[0, j].imshow(compuesto(s2, bandas, ["B4", "B3", "B2"]), interpolation="nearest")
        axs[0, j].set_title(f"#{int(f['selection_rank'])} {str(f['acquisition_date'])[:10]}\n{f['province_name']}", fontsize=8)
        codigos, paleta, _ = codigos_y_paleta(f)
        mapa_etiquetas(axs[1, j], mb, codigos, paleta)
    for ax in axs.ravel():
        ax.set_xticks([]), ax.set_yticks([])
    fig.suptitle(titulo, fontsize=11)
    fig.tight_layout()
    Path(salida).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(salida, dpi=110)
    plt.close(fig)
    return Path(salida)


def mapa_puntos(geojson_paths, df, salida):
    """Mapa por region: contorno del poligono de muestreo y puntos coloreados por clase."""
    import matplotlib.pyplot as plt
    regiones = list(geojson_paths)
    fig, axs = plt.subplots(1, len(regiones), figsize=(6 * len(regiones), 7), squeeze=False)
    clases = sorted(df.class_name.unique())
    colores = dict(zip(clases, plt.cm.tab10.colors))
    for ax, rid in zip(axs[0], regiones):
        g = json.loads(Path(geojson_paths[rid]).read_text(encoding="utf-8"))["features"][0]["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        for poly in polys:
            for ring in poly:
                x, y = zip(*ring)
                ax.plot(x, y, color="0.5", lw=0.7)
        d = df[df.region_id == rid]
        for c in clases:
            s = d[d.class_name == c]
            ax.scatter(s.longitude, s.latitude, s=28, color=colores[c], label=f"{c} ({len(s)})", edgecolor="k", lw=0.3)
        ax.set_title(rid)
        ax.set_aspect(1 / np.cos(np.radians(d.latitude.mean())) if len(d) else 1)
        ax.legend(fontsize=7, loc="best")
    fig.tight_layout()
    Path(salida).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(salida, dpi=110)
    plt.close(fig)
    return Path(salida)


def hoja_resumen(df, raiz, bandas, salida, ncols=10, titulo=""):
    """Hoja de contactos RGB compacta (ncols por fila) de un conjunto de parches, para presentacion/revision global."""
    import matplotlib.pyplot as plt
    n = len(df)
    nrows = max(-(-n // ncols), 1)
    fig, axs = plt.subplots(nrows, ncols, figsize=(1.7 * ncols, 1.95 * nrows), squeeze=False)
    for ax in axs.ravel():
        ax.axis("off")
    for k, (_, f) in enumerate(df.iterrows()):
        s2, _mb = leer_parche(raiz, f)
        ax = axs[k // ncols, k % ncols]
        ax.imshow(compuesto(s2, bandas, ["B4", "B3", "B2"]), interpolation="nearest")
        ax.set_title(f"{f['province_name'][:11]}\n{str(f['acquisition_date'])[5:10]}", fontsize=6)
    fig.suptitle(titulo, fontsize=10)
    fig.tight_layout()
    Path(salida).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(salida, dpi=110)
    plt.close(fig)
    return Path(salida)
