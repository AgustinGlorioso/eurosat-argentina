# Subconjuntos de sensibilidad (fijados antes de evaluar el modelo)

**Fecha de registro: 2026-11-07, antes de cualquier evaluación del modelo sobre `dataset_argentina_v4`.** La regla y el umbral no se
ajustan con los resultados de la evaluación; si alguna vez se cambiaran, se registra como decisión nueva en `DATASET_CHANGELOG.md`.

## SeaLake «sin agua abierta visible»

**Por qué:** la etiqueta de SeaLake sale de OpenStreetMap + ESA WorldCover 2021 (agua ≥ 0,90 en la huella), pero la imagen es de 2024.
En algunos parches el lago sigue siendo un lago, pero la imagen casi no muestra agua libre: vegetación flotante (camalotes), agua muy
turbia o laguna seca. El usuario decidió **mantenerlos** (criterio de SeaLake: se acepta si el cuerpo de agua ocupa el parche aunque esté
cubierto o turbio; se rechaza si está seco o hay tierra) y **no cambiar sus fechas**. Para no sobreestimar ni subestimar la
generalización de esa clase, se reporta SeaLake **completo** y **sin este subconjunto**.

**Regla (solo con las 13 bandas del propio parche, nada del modelo):**
`NDWI = (B3 − B8) / (B3 + B8)` por píxel sobre los 64×64 píxeles del `<id>.tif` exportado;
`fraccion_ndwi_positivo` = proporción de píxeles con NDWI > 0;
el parche pertenece al subconjunto si **`fraccion_ndwi_positivo < 0,5`** (estricto).
Implementación: `src/argentina_patches/sensibilidad.py` (`subconjunto_sealake`), con tests.

**Resultado sobre v4 (39 SeaLake, 11 en el subconjunto):** archivo `docs/subconjunto_sealake_sin_agua_abierta_visible.csv`
(una fila por SeaLake con sus métricas y la marca `sin_agua_abierta_visible`).

| Región | En el subconjunto | SeaLake de la región |
|---|---|---|
| Buenos_Aires | 6 | 20 |
| Litoral | 5 | 19 |

Parches: `Buenos_Aires_SeaLake_0002`, `_0004`, `_0010`, `_0012`, `_0014`, `_0017`; `Litoral_SeaLake_0004`, `_0005`, `_0006`, `_0014`, `_0017`.

Observaciones:
- **Con vegetación** (NDVI medio ≥ 0,2): `Buenos_Aires_SeaLake_0004`, `_0012`, `_0014`; `Litoral_SeaLake_0014` (NDVI 0,70, el más extremo) y `Litoral_SeaLake_0017`.
  El resto (NDVI 0,03–0,14) parece agua turbia o brillante.
- **Hay un solo caso cercano al umbral:** `Buenos_Aires_SeaLake_0017` (0,448). Ningún parche queda entre 0,45 y 0,65, de modo que la
  asignación no es sensible a pequeñas variaciones del umbral.
- `Litoral_SeaLake_0014` se reabrió y aceptó el 2026-11-07 (ver changelog) y entra en el subconjunto.

## Cómo usarlo en la evaluación
1. Unir las predicciones con el CSV por `patch_id`.
2. Reportar para SeaLake: métricas con los 39 parches y con los 28 restantes (`sin_agua_abierta_visible == False`), por región y en total.
3. Las demás clases no tienen subconjunto definido. No agregar subconjuntos nuevos después de ver resultados sin declararlo como análisis
   exploratorio.
4. Esto es un análisis de sensibilidad: **no** cambia el contenido de v4 ni se usa para ajustar umbrales ni hiperparámetros.

## Limitaciones
- NDWI con B3/B8 (verde/NIR) puede ser ≤ 0 en agua muy turbia aunque sea agua; por eso el subconjunto mezcla vegetación flotante, agua
  turbia y lagunas secas. No distingue entre esas causas (el NDVI de la tabla es solo orientativo).
- Es una medida de la imagen de 2024; no dice nada sobre el estado del cuerpo de agua en 2021.
