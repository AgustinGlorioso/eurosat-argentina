# Esquema recomendado para el manifiesto

Una fila por parche. Conservar fallos y descartes; no guardar solo las muestras aceptadas.

Campos mínimos:
- `patch_id`: ID estable y único, por ejemplo `Buenos_Aires_Forest_0001`
- `region_id`: `Buenos_Aires` o `Litoral`
- `class_name`: clase EuroSAT objetivo
- `longitude`, `latitude`: centro del parche en EPSG:4326
- `label_source`, `label_year`, `mapbiomas_codes`
- `class_fraction`: proporción estimada de píxeles de la clase
- `sentinel2_collection`, `sentinel2_image_id`, `acquisition_date`
- `scene_cloud_percent`, `pixel_mask_fraction`
- `crs`, `transform`, `width`, `height`, `band_names`
- `raw_path`, `label_raster_path`
- `status`: `candidate`, `selected`, `downloaded`, `qc_failed`, `needs_review`, `accepted`, `rejected`, `error` (`selected` y `qc_failed` agregados en v0.3.0; las transiciones permitidas están en `src/argentina_patches/manifest.py`)
- `qc_flags` (JSON: avisos automáticos, p. ej. `sin_dato`, `fraccion_clase_bajo_umbral`; informan al revisor, no rechazan), `review_reason` (uno de `review.reason_codes`), `selection_rank`, `is_reserve`, `selection_method`: agregados en v0.5.0
- `review.csv` es un historial append-only (`patch_id, decision, reason, note, reviewer, review_date`); el manifiesto guarda la última decisión.
- `province_code`, `province_name`, `dominant_code`, `code_fractions`, `target_season`, `season`, `season_reassigned`, `pixel_valid_fraction`, `attempts`: agregados en v0.3.0
- `review_decision`, `review_note`, `reviewer`, `review_date`
- `error_message`, `pipeline_version`, `config_version`

Las filas `accepted` deben poder regenerarse a partir del manifiesto, la configuración y el código versionado.
