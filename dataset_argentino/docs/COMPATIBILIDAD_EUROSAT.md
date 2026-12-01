# Compatibilidad EuroSAT-MS ↔ dataset argentino (v3)

Notebook: `notebooks/ee-argentina-regional-v5-compatibilidad-eurosat.ipynb` (módulo `src/argentina_patches/compat.py`).
Muestra de EuroSAT-MS: 150 parches por clase de `train.csv` (semilla 42; 1.500 en total, 750 de las 5 clases comunes) contra los 183 parches de `dataset_argentina_v3`.
Fecha del análisis: 2026-11-04. Es solo lectura; no se modificó ningún dato.

## Resultado

| Chequeo | Resultado | Valor |
|---|---|---|
| Forma (13 × 64 × 64) y tipo (`uint16`) | OK | idénticos |
| `class_id` = `label_map.json` de EuroSAT | OK | AnnualCrop 0, Forest 1, HerbaceousVegetation 2, Pasture 5, PermanentCrop 6 |
| B1 (aerosol costero), mediana | OK | 1260 vs 1262 |
| B10 (cirro), mediana | OK | 13 vs 12 |
| B9 (vapor de agua), mediana | OK | 859 vs 740 (varía con la humedad) |
| Orden de bandas (discrepancia de correlaciones, menor = más parecida) | OK | actual 0,087 · B8A en la posición 9: 0,242 · azar: 0,417 |
| Remuestreo: ¿vecino más cercano? | OK (no lo es) | píxeles iguales al primero de su bloque 2×2: 0,28 vs 0,26 |
| **Remuestreo: nitidez de bandas de 20 m relativa a B8** | **ATENCIÓN** | EuroSAT 0,175 · Argentina 0,277 (× 1,59); control de 10 m: × 0,90 |

## Interpretación
- **Escala y procesamiento:** ambos son DN `uint16` de nivel L1C sin corrección atmosférica. Las bandas atmosféricas, que casi no dependen de la cobertura, coinciden (B10 ≈ 12–13).
- **Orden de bandas:** el orden actual (`B1…B12, B8A`) reproduce la estructura de correlación de EuroSAT mucho mejor que el orden espectral alternativo o el azar.
- **Nitidez:** las bandas de 20 m y 60 m de EuroSAT son más suaves que las nuestras (bicubic de Earth Engine) en un factor ≈ 1,6. El control de 10 m (B2, B3, B4) da ≈ 0,9, así que no se explica por diferencias de contenido. Un suavizado gaussiano de σ ≈ 0,8 px (20 m) y σ ≈ 0,6 px (60 m) igualaría la nitidez.
- **Qué dice el paper de EuroSAT** (`docs/EuroSAT_paper.pdf`, sección IV.B «Band Evaluation»): las bandas de menor resolución se llevaron a 10 m «using cubic-spline interpolation [8]». La frase está en el experimento por bandas; la sección de creación del dataset no nombra el método (source.coop solo dice «resampled»). El paper también aclara que el dataset no tiene corrección atmosférica (coincide con nuestro chequeo de B10) y que se conservaron a propósito parches con tinte de color.
- **Spline cúbico no es lo mismo que más suave:** en una prueba sintética con 183 parches reales (bajar B8 de 10 a 20 m y volver a subir), la nitidez conservada es: vecino más cercano 0,97 · bicubic (Keys) 0,424 · **spline cúbico interpolante 0,435** · bilineal 0,310 · **B-spline cúbico no interpolante 0,203** (el de `gdalwarp -r cubicspline`). Cambiar nuestro bicubic por un spline cúbico interpolante casi no cambiaría nada (≈ 3 %); el 1,6× de EuroSAT queda entre bilineal y B-spline suavizante. Hipótesis sin verificar: EuroSAT usó un B-spline suavizante y además reproyectó los parches (sus grillas miden ≈ 10,005 m).
- **Diferencias por clase** (espectros, NDVI, SMD): esperables por el cambio geográfico; por ejemplo, NDVI de Forest 0,73 (EuroSAT) vs 0,53 (Argentina) y de PermanentCrop 0,36 vs 0,65.
- **Normalización:** con las medias y desvíos de EuroSAT, las medias argentinas por banda quedan dentro de ±0,25 desvíos.

## Qué hacer
1. Normalizar siempre con las estadísticas de EuroSAT (train).
2. Evaluar el modelo **con y sin** el suavizado de las bandas de 20/60 m (celda 10 del notebook) para medir si el remuestreo afecta el resultado. Es un análisis de sensibilidad: no reemplaza al dataset v3.
3. Mencionar en el trabajo que el paper de EuroSAT indica spline cúbico (sin más detalle), que el nuestro es bicubic y que las bandas de 20/60 m resultan ≈ 1,6 veces más nítidas. El experimento está en `Experimentos.md` del proyecto de la solución (E5).
