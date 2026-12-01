# Definición de regiones — `regions_v2`

Fuente: capa **Provincia** (polígonos) del IGN, descargada por el usuario a `geometries/raw/` (sin modificar). Los hash SHA-256 de cada archivo están en `geometries/regions_v2/regions_v2.json`.

| Región | Provincias (código INDEC) | Archivos raw |
|---|---|---|
| `Buenos_Aires` | Buenos Aires (06), CABA (02) | `BuenosAires.json`, `CABA.json` |
| `Litoral` | Chaco (22), Corrientes (18), Entre Ríos (30), Formosa (34), Misiones (54), Santa Fe (82) | `Litoral.json` |

Tope de 10 parches por provincia y clase en el Litoral (`province_cap_per_class`). Buenos Aires sin tope.

## Versiones
- `regions_v1`: Buenos Aires sin CABA (el archivo entregado no la incluía). Se conserva en `geometries/regions_v1/`; no se usa.
- `regions_v2`: v1 + CABA. Vigente.

## Polígono de muestreo
`geometries/regions_v2/<region>_sampling.geojson` = región con buffer interno de 600 m y simplificación de 100 m (Douglas-Peucker). Margen garantizado al borde ≥ 500 m, mayor que la semidiagonal del parche (452,55 m); el margen se mide y se verifica al construir. La geometría sin simplificar (de `geometries/raw`) se usa para el chequeo exacto de que la huella 64×64 esté cubierta por la región.

Los GeoJSON acotan la búsqueda de candidatos (tamaño apto para Earth Engine); no sustituyen el QC por parche.

Las dos regiones comparten frontera (Buenos Aires con Santa Fe y Entre Ríos). Con el buffer interno los polígonos de muestreo quedan separados ≥ 1 km, y la distancia mínima de 10 km entre centros se aplica también entre regiones para la misma clase.

## Reproducir
```
python scripts/build_regions.py      # idempotente: no sobrescribe si el contenido difiere
pytest tests
```
Dependencias en `requirements.txt`.
