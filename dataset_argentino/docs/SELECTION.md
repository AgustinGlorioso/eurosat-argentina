# Método de selección espacial y temporal

## Cambio v0.4.0: de `maximin` a `kmeans_balanced`
El dry-run con maximin (farthest-point) mostró un sesgo a la periferia. Mediana de km al borde de la región, candidatos vs. seleccionados:

| Región × clase | Candidatos | Maximin |
|---|---|---|
| Buenos_Aires × HerbaceousVegetation | 90,9 | 18,1 |
| Litoral × AnnualCrop | 47,6 | 26,1 |
| Litoral × Forest | 55,1 | 38,3 |

Un voraz al azar (el del notebook original) no tiene ese sesgo pero agrupa más los puntos (vecino más cercano ≈ 55 km frente a ≈ 120 km). `kmeans_balanced` conserva la distribución de los candidatos y reparte los puntos de forma pareja (vecino más cercano 42–142 km en los datos reales).

## Algoritmo (`selection.seleccionar_kmeans_balanceado`)
1. Descarta candidatos a < 10 km de puntos ya ocupados (otras regiones, misma clase).
2. Agrupa los candidatos en *n* grupos geográficos (k-means++ con semilla, longitudes escaladas por cos φ).
3. Toma un candidato al azar por grupo (semilla fija), respetando 10 km y el tope por provincia.
4. Completa hasta *n* con el resto de elegibles al azar si algún grupo no pudo aportar.
Todo es determinista dada la semilla. La escasez se informa; nunca se rellena relajando criterios.

## Lista de reserva
`reserve_factor: 2.0` → además de los 20 principales (rank 1–20) se ordenan hasta 20 de reserva (`is_reserve=True`, rank 21–40) con la misma distancia mínima respecto de los principales. La reserva **no** se consulta ni se descarga hasta que se necesite para reponer rechazos de la revisión humana (`asignar_escenas(..., incluir_reserva=True)`).
El tope por provincia rige dentro de cada lista; al reponer hay que verificarlo sobre los parches **aceptados**.

## Asignación de estación y escena
- Estación objetivo balanceada (DEF/MAM/JJA/SON, diferencia ≤ 1) por lista, con rotación estable según (región, clase).
- Escena: la de mayor fracción de píxeles válidos (Cloud Score+, `cs_cdf ≥ 0,6`) dentro de la estación, con fracción inválida ≤ 1 %, que cubra la huella, máx. 2 parches por escena y por región × clase; desempate determinista (crc32). Si la estación no tiene escena válida se reasigna a la estación menos representada, sin relajar el umbral.
- La caché de opciones de escena se indexa por `patch_id` + coordenadas: una selección distinta nunca reutiliza escenas de otro punto.

## Cambio de método = archivo, no borrado
`pipeline.archivar_si_metodo_distinto` mueve `selection/`, `scene_options/` y `patch_manifest.csv` a `archive_<método previo>_<marca>/` cuando el método guardado difiere del de la config, y se niega si el manifiesto ya tiene parches descargados o revisados. Los candidatos no cambian y se reutilizan.
