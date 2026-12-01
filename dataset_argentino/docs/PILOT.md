# Piloto de extracción (rank 1–5 por región × clase)

Notebook: `notebooks/ee-argentina-regional-v2-piloto.ipynb`. Alcance: 49 parches (4 en Buenos_Aires × PermanentCrop), ≈ 5,6 MB y ≈ 147 llamadas a Earth Engine.

## Compuerta de descarga
`CONFIRMAR_DESCARGA = False` (celda 4) por defecto. Cerrada: se calcula y muestra el plan (parche, región, clase, provincia, estación, fecha y escena, si ya está en disco, MB y llamadas estimadas) sin llamar a `computePixels` ni escribir archivos. Abierta: descarga reanudable; tras cada parche se guarda el manifiesto.

## Qué se descarga
- 13 bandas Sentinel-2 `COPERNICUS/S2_HARMONIZED` en el orden de EuroSAT-MS (`B1…B12, B8A`), `uint16`, remuestreo bicubic de 20/60 m a 10 m (negativos recortados a 0), grilla 64×64 en el CRS nativo de la escena.
- Raster de etiquetas MapBiomas Colección 2 (`classification_2024`), `uint8`, nearest, sin dato = 0.
- Archivos: `data/raw/<región>/<clase>/<patch_id>.tif` y `<patch_id>_mb.tif`. Nunca se sobrescribe: un archivo previo válido se adopta; uno inválido se renombra `.bad_<marca>`.

## Controles automáticos (informan, no rechazan)
Estructura del GeoTIFF (bandas, tamaño, transform, CRS) → si falla, el parche queda en `error` y el archivo se aparta. Avisos en `qc_flags`: píxeles sin dato > 1 %, bandas planas, fracción de clase real (sobre el raster descargado) bajo el umbral de la clase. Todo parche descargado pasa a `needs_review`.

## Criterios de revisión humana (fijados antes de descargar)
Motivos: `ok`, `ambiguous_label`, `cloud_haze`, `shadow`, `mixed_cover`, `label_mismatch`, `water_dominates`, `nodata_edge`, `other`. Aceptar exige `ok` o `ambiguous_label`; rechazar exige otro motivo.

**`ambiguous_label` (agregado el 2026-11-03, a pedido del usuario).** La etiqueta MapBiomas es coherente con lo visible según *su* definición de clase, pero el parche no es típico de la clase EuroSAT (p. ej. bosque abierto, código 4, con 20–65 % de copas). Se **acepta** y queda marcado para un análisis de sensibilidad (resultados con y sin ellos; `revision.ambiguos_aceptados`). `label_mismatch`, en cambio, es para cuando lo visible *contradice* la etiqueta (un río o un casco urbano etiquetados como bosque) y sí se rechaza. Esto reemplaza la versión anterior del criterio de Forest, que rechazaba el bosque abierto de aspecto ralo: contradecía la decisión de usar los tres códigos (3, 4 y 6) de la propuesta.

| Clase | Se acepta si… |
|---|---|
| Forest | la etiqueta es coherente con bosque cerrado, abierto o inundable (códigos 3, 4, 6): `ok` si es típico; `ambiguous_label` si es bosque abierto de aspecto ralo; `label_mismatch` solo si lo visible contradice la etiqueta (sin árboles) |
| HerbaceousVegetation | predomina vegetación herbácea; `water_dominates` si el agua abierta supera ≈ 30 % (relevante para el código 11) |
| AnnualCrop | se ven lotes agrícolas (cultivo, rastrojo o suelo labrado) |
| Pasture | pastura o pastizal manejado, sin cultivo ni monte dominante |
| PermanentCrop | patrón de plantación visible (hileras, cultivo arbustivo o arbóreo perenne) |

## Regla del umbral de Cloud Score+
Si más del 10 % de los parches revisados se rechaza por `cloud_haze` o `shadow`, `min_clear_score` pasa de 0,60 a 0,65 y se repite el piloto. Se decide con la revisión humana, no con ningún resultado del modelo.

## Hallazgo del primer piloto (2026-11-03) y regeneración
El primer piloto (49 parches, 0 errores) mostró que la fracción de clase de los candidatos estaba inflada: se dividía por 455 píxeles fijos, pero MapBiomas está en EPSG:4326 y a latitudes medias un píxel de «30 m» es más angosto (× cos φ), así que la huella contiene más píxeles. En los parches sin tope, fracción real / fracción de candidatos = 0,845 y cos φ medio = 0,849; 18 de 49 parches quedaron bajo el umbral de su clase. Corrección: dividir por el total del histograma (`hist_total_v2`). Los candidatos viejos se rechazan (`RuntimeError`) y la corrida anterior se archiva con `pipeline.archivar_corrida` (compuerta `CONFIRMAR_ARCHIVO`) desde `ee-argentina-regional-v2.1-regeneracion.ipynb`. Los 49 parches del primer piloto no se revisan: se regeneran y se vuelven a descargar.

## Revisión
Galería PNG por región × clase y mapa en `outputs/reports/pilot/`; visor con revisor, motivo y nota. Cada decisión queda en `review.csv` con su fecha; cambiar una decisión la reabre sin borrar el historial.
