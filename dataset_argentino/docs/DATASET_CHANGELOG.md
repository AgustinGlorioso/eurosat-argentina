# Historial de versiones del dataset aceptado

Cada versión es una carpeta inmutable en `data/processed/` (la exportación copia, nunca sobrescribe).

## dataset_argentina_v1 (2026-11-04) — 183 parches
Primera exportación tras la revisión humana completa (197 revisados: 183 aceptados, 14 rechazados). Todas las cuotas cumplidas (20 por clase y región; Buenos_Aires × PermanentCrop = 3, escasez reconocida).

## dataset_argentina_v2 (2026-11-04) — 183 parches
Segunda mirada a parches con bruma o contenido atípico detectados en las hojas de contacto (indicador orientativo: percentil 1 de la banda azul B2). Se reabrieron y se rechazaron 9 parches, repuestos con reserva:

| Sale de v1 | Motivo | Entra en v2 |
|---|---|---|
| Litoral_Forest_0011, Litoral_PermanentCrop_0015, Litoral_AnnualCrop_0013, Litoral_Pasture_0016, Litoral_Pasture_0021, Litoral_HerbaceousVegetation_0017, Litoral_HerbaceousVegetation_0001 | `cloud_haze` («mucha bruma») | reserva de la misma combinación |
| Buenos_Aires_HerbaceousVegetation_0012 | `other` («mucho suelo vacío») | Buenos_Aires_HerbaceousVegetation_0024 / 0025 |
| Buenos_Aires_HerbaceousVegetation_0020 | `other` («franjas de un cerro») | |

Además, Litoral_Forest_0001 pasó de `shadow` a `cloud_haze`. Rechazados por nube/bruma/sombra en total: 9 de 208 revisados (4,3 %), por debajo del 10 % de la regla del umbral de Cloud Score+: `min_clear_score` se mantiene en 0,6.

Verificación de v2: `index.csv` coincide con los aceptados del manifiesto; 366 GeoTIFF; ningún hash distinto; estructura 13 × 64 × 64 `uint16` a 10 m; sin duplicados ni huellas superpuestas; distancia mínima entre centros 1,63 km (clases distintas).

### Observaciones abiertas sobre v2
- `Litoral_Forest_0020` (bruma muy densa, sin información visible) y `Litoral_HerbaceousVegetation_0009` siguen aceptados como `ok`.
- Tope provincial (≤ 10 por provincia y clase en `Litoral`) superado por 1 en Pasture/Santa Fe y PermanentCrop/Misiones: la reserva se sorteó con su propio tope y la reposición no lo verificaba. Corregido en el código (`pipeline.reserva_respetando_tope`, `revision.excedentes_tope`, motivo `province_cap`); los datos se corrigieron en la v3.

## dataset_argentina_v3 (2026-11-04) — 183 parches (versión vigente)
Cierra las dos observaciones abiertas de la v2. Se reabrieron y rechazaron 4 aceptados, repuestos con reserva:

| Sale de v2 | Motivo | Entra en v3 |
|---|---|---|
| Litoral_Forest_0020, Litoral_HerbaceousVegetation_0009 | `cloud_haze` (bruma muy densa) | Litoral_Forest_0024 (Chaco), Litoral_HerbaceousVegetation_0029 (Corrientes) |
| Litoral_Pasture_0023 (Santa Fe), Litoral_PermanentCrop_0025 (Misiones) | exceden el tope provincial de 10 (registrados como `other` con nota, porque la v3 se hizo con la configuración anterior, sin el motivo `province_cap`) | Litoral_Pasture_0026 (Corrientes), Litoral_PermanentCrop_0026 (Entre Ríos) |

Además se descargaron y rechazaron por exceder el tope provincial Litoral_Pasture_0024 y Litoral_Pasture_0025 (Santa Fe), porque la reposición de esa corrida aún no saltaba las provincias en el tope. Así, de los 7 rechazos `other`, 4 son exclusiones por tope provincial y no de calidad.

Verificación de v3 (sobre el zip exportado): `index.csv` coincide con los 183 aceptados del manifiesto; 366 GeoTIFF; ningún hash distinto; estructura 13 × 64 × 64 `uint16` a 10 m; sin duplicados ni huellas superpuestas; distancia mínima entre centros 1,63 km (clases distintas); tope provincial respetado (máximo 10; Pasture/Santa Fe y PermanentCrop/Misiones en el tope); 110 fechas distintas. Rechazos por nube/bruma: 12 de 215 revisados (5,6 %), por debajo del 10 % de la regla del umbral: `min_clear_score` se mantiene en 0,6. Indicador de bruma (B2, percentil 1) máximo en v3: 1243, sin casos ≥ 1300 (en v1 había 6).

## Exploración de las 5 clases restantes (2026-11-05) — sin cambios en v3
- Paper de EuroSAT (`docs/EuroSAT_paper.pdf`, sección III-A/B): las 10 clases se eligieron por ser visibles a 10 m y estar bien cubiertas por el **Urban Atlas europeo**; Residential se creó con las clases de «urban fabric» del Urban Atlas. Hubo revisión manual de los 27.000 parches (se descartaron mal etiquetados y nieve/hielo). No se aplicó corrección atmosférica y se conservaron parches con tinte de color.
- Implicancia: Residential, Industrial y Highway son clases de **uso urbano** (Urban Atlas), distintas de la cobertura de MapBiomas. MapBiomas tiene `33` (ríos, lagos y océano, sin separar) y `24` (áreas urbanas, sin separar tipos).
- Se agregó `src/argentina_patches/disponibilidad.py` y el notebook `ee-argentina-regional-v6-disponibilidad-5-clases.ipynb` (solo lectura: conteos por fuente y región). Salidas en `data/metadata/availability/`. Pendiente de ejecutar en Colab.

## Paso A del plan de las 5 clases nuevas (2026-11-05) — config v0.6.0, sin datos nuevos
Plan: `docs/PLAN_5_CLASES_NUEVAS.md`. Cambios de código y configuración (v3 intacta):
- `config/project.yaml` v0.6.0 (copia de la anterior en `config/project.v0.5.1.yaml`): clases River, SeaLake, Highway, Industrial y Residential con criterios, fuente de etiqueta OSM + WorldCover v200 (2021), `sampling.quota_overrides` + `Litoral/SeaLake: 18` y `sampling.province_cap_overrides: {"Litoral/Highway": null}`.
- Nuevo `src/argentina_patches/labels.py` (regla única de cumplimiento para MapBiomas y WorldCover), `config.tope_provincial`, `pipeline.candidatos_wc` y `candidatos_combo_wc`; `asignar_escenas` registra fuente, año, `label_codes`, `osm_id` y `osm_tag` por clase; el manifiesto suma `label_codes`, `osm_id` (se lee como texto) y `osm_tag`; `revision.verificar_tope_provincia` respeta las excepciones.
- Reglas de revisión humana fijadas antes del piloto: `docs/REVISION_5_CLASES.md`.
- Pendiente (pasos B y C del plan): descarga de la etiqueta WorldCover y validación en `extract.py`, visor, ensamblado v4. Notebooks anteriores con la config v0.6.0: `v2` y `v2.1-regeneracion` recorren `list(cfg['labels']['classes'])` y fallarían con las clases nuevas (no tienen `mapbiomas_codes`); en `v2-piloto` y `v3-lote` solo aparecerían clases de más en un desplegable; `v4` y `v5` no se ven afectados. Para reproducir la v3 usar `config/project.v0.5.1.yaml`.

## Paso B del plan de las 5 clases nuevas (2026-11-05): notebook de selección — sin datos nuevos
- Nuevo `notebooks/ee-argentina-regional-v8-seleccion-5-clases.ipynb` (candidatos desde v7, selección, escenas) y `reports.cercanos_a_existentes`. El notebook comprueba que el manifiesto sea el de la v3 (215 filas, 183 aceptadas) antes de escribir y hace una copia en `data/metadata/backups/`; la escritura del manifiesto requiere `CONFIRMAR_MANIFIESTO = True`.
- Ensayo local de las celdas 2–5 con los datos reales de v7 (sin Earth Engine): las 10 combinaciones región × clase llegan a su cuota de principales (20; Litoral × SeaLake 18); reserva: Buenos_Aires × SeaLake 7, Litoral × SeaLake 0, Litoral × Highway 7 (19 de Santa Fe y 1 de Entre Ríos entre los principales), las demás 20. Cuatro parches principales quedan a < 1 km de otro de otra clase (Industrial/Residential de Buenos Aires).

## Paso C del plan de las 5 clases nuevas (2026-11-06): extracción con etiqueta WorldCover y visor — piloto sin ejecutar
- `ee_ops.imagen_etiquetas_clase` (MapBiomas o WorldCover v200 según la clase); `extract.extraer` pasa `class_name` al descargador si lo acepta y valida el raster descargado con `labels.evaluar_etiqueta` (aviso `criterio_no_cumplido` para WorldCover; `fraccion_clase_bajo_umbral` para MapBiomas, sin cambios); `qc_flags` guarda además las fracciones de agua y construido (`etiqueta`). El archivo `*_mb.tif` contiene la etiqueta de la fuente de cada clase (MapBiomas o WorldCover).
- `viewer`: paleta WorldCover, fracciones de agua/construido, cumplimiento del criterio y etiqueta OSM en el visor y las galerías.
- Nuevo `notebooks/ee-argentina-regional-v9-piloto-5-clases.ipynb` (piloto de 50 parches con compuerta `CONFIRMAR_DESCARGA`, galerías, visor y reglas del 30 % y del 10 %). Ensayo local de punta a punta con descargas simuladas: plan de 50 parches, galerías y resumen de revisión sin errores. La descarga real de WorldCover desde Earth Engine no se probó fuera de Colab.

## Piloto de las 5 clases nuevas, revisado (2026-11-06) — sin cambios de datos
- Descarga real de WorldCover validada: 50 de 50 parches sin errores ni avisos; diferencia entre la fracción del raster descargado y la medida en v7: media ≈ 0, máximo 0,011.
- Revisión humana (50 decisiones, un revisor, una decisión por parche): 42 aceptados y 8 rechazados. Rechazos: Industrial 5 de 10 (`label_mismatch`: «barrio residencial»), Highway 1 (`mixed_cover`: industria), Residential 1 (`mixed_cover`: descampado), River 1 (`label_mismatch`: estero sin cauce), SeaLake 0. Nube/bruma/sombra: 0 %.
- **La regla previa del 30 % se activa solo en Industrial (50 %)**: los criterios de Industrial se revisan antes del lote, como se fijó en `docs/REVISION_5_CLASES.md`. Las demás clases (≤ 10 %) pasan al lote sin cambios.
- Análisis sobre esos 10 parches (n pequeño, no concluyente): los rechazados tienen un polígono OSM de origen más chico (mediana de lado máximo 249 m contra 384 m en los aceptados); la fracción de píxeles con NDVI < 0,10 no separa (un barrio denso rechazado tiene 0,81); la mayor mancha contigua de NDVI < 0,10 es mucho mayor en Industrial aceptado (mediana 857 px) que en Residential aceptado (mediana 21 px), pero un barrio denso rechazado tiene 3.251 px.

## Reselección de Industrial, parte de código (2026-11-06) — config v0.6.1, sin datos nuevos
- `labels.classes.Industrial.osm_min_side_m: 300`; `pipeline.candidatos_wc` excluye (`osm_polygon_too_small`) los candidatos cuyo polígono OSM mide menos y falla en voz alta si faltan `ancho_m`/`alto_m`.
- `seleccionar_combo` admite `n_principales`, `n_reserva`, `rank_inicial` y `cuenta_previa` (aceptados previos por provincia para el tope); los métodos de selección aceptan `cuenta_previa`. Sin esos parámetros el comportamiento no cambia.
- Nuevo estado de manifiesto `superseded` (terminal, desde `selected`); `asignar_escenas` no cuenta los `superseded` en el cupo de escena.

## Reselección de Industrial, notebook v8b (2026-11-06) — preparado, sin ejecutar en Colab
- Nuevo `notebooks/ee-argentina-regional-v8b-reseleccion-industrial.ipynb` con compuertas `CONFIRMAR_ARCHIVO` y `CONFIRMAR_MANIFIESTO`. Ensayo local sobre una copia de los datos reales con Earth Engine simulado: el manifiesto pasa de 413 a 443 filas; solo cambian las 30 filas `selected` de Industrial (rank 6–20) que pasan a `superseded` y las 30 nuevas (rank 21–35); el piloto y las demás clases quedan idénticos.
- Con el filtro de 300 m: 313 candidatos en Buenos_Aires y 101 en Litoral. Selección nueva (por región): 15 principales y reserva de 20 (Buenos_Aires) y 16 (Litoral); mediana del lado mayor del polígono de los principales ≈ 600 m (la selección anterior: 160 m; solo 9 de sus 30 principales cumplirían el filtro). Litoral: 8 de Santa Fe, 2 de Chaco, 2 de Entre Ríos, 1 de Formosa, 1 de Misiones, 1 de Corrientes.
- Con el filtro, de los 10 parches del piloto 3 de los 5 rechazados habrían quedado fuera y 1 de los 5 aceptados (Litoral_Industrial_0004).
- Regla fijada antes de revisar los nuevos: si más del 30 % de los 30 nuevos principales de Industrial (rank 21–35) se rechaza por motivos distintos de nube/bruma/sombra, se pasa a la opción (C).

## Notebook v10: lote por clase y rango, primero Industrial rank 21–35 (2026-11-06) — preparado, sin ejecutar en Colab
- `extract.plan_descarga` / `extraer` aceptan `clases` y `rank_min` (sin ellos el comportamiento es el de siempre). Nuevos `reports.huellas_solapadas` y `reports.solapa_con` (huellas de 640 m alineadas a norte-este) y `pipeline.reserva_sin_solape` (reserva que respeta el tope provincial y no solapa con ningún parche vigente).
- Hallazgo previo a la descarga: único solape entre los parches vigentes, `Litoral_Industrial_0026` (nuevo) y `Litoral_Residential_0019` (principal pendiente, ~41 % de área compartida). El notebook lo resuelve (compuerta `CONFIRMAR_MANIFIESTO`): marca el Residential como `superseded` (`solapa_con_<otro>`) y repone con la siguiente reserva de Residential sin solape, con escena.
- Ensayo local sobre una copia de los datos reales con Earth Engine y descargas simulados: detecta el par, repone con `Litoral_Residential_0021` (reserva, rank 21), plan de 30 parches (15 por región), descarga simulada, galerías, funciones de los botones del visor y regla del 30 % sin errores; no quedan solapes. Resultado de revisión simulado, solo para probar la lógica.


## 2026-11-06 — Propuesta (D) aprobada: re-anclaje de Industrial (paso 1 de 2: informe en seco)
- Motivo: v10 Industrial rechazó 14/30 (47 %, > 30 %) → opción (C). El usuario observó que al desplazar la ventana aparece más industria; medición preliminar con cajas OSM: cobertura industrial en la huella, mediana 0,99 (aceptados) vs 0,32 (rechazados).
- Aprobado: `max_shift_m=320`, `step_m=40`, `osm_min_cover=0.50`, rescate de sitios rechazados permitido (`reanchor_de`), los 21 aceptados no se re-anclan. Documento: `docs/PROPUESTA_D_REANCLADO_INDUSTRIAL.md`.
- Config 0.6.2 (backup `config/project.v0.6.1.yaml`): `labels.classes.Industrial.reanchor`.
- Código: `src/argentina_patches/reanchor.py` (`cargar_poligonos`, `guardar_poligonos`, `cargar_cache`, `IndiceCategoria`, `mascara_categoria`, `reanclar`; cobertura por pixel a 10 m con imagen integral). Tests: `tests/test_reanchor.py` (10). Suite: 148 pasan.
- Notebook `ee-argentina-regional-v11-reanclado-industrial.ipynb`: solo lectura sobre manifiesto/review; compuerta `CONFIRMAR_PBF` para bajar el PBF a disco de Colab y escribir el cache `availability/v11/`; salidas `reanchor/<region>__Industrial.csv`, `outputs/reports/reanchor/informe_v10_revisados.csv` y hoja de contacto.
- Ensayado localmente con poligonos SINTETICOS (cajas OSM): el cableado funciona; las cifras de ese ensayo NO son validas. Geometria real y PBF no probados.
- Hallazgo: `osm_id` de los candidatos mezcla ids reales de OSM (caches de Overpass, p. ej. BA) con contadores de linea (caches del PBF, p. ej. Litoral). No sirve para cruzar con OSM; `reanchor_de` se resuelve por coordenadas.
- Pendiente (v12): WorldCover en la huella nueva, reseleccion con `cuenta_previa`, solapes, columnas nuevas del manifiesto (`anchor_lon/lat`, `anchor_shift_m`, `osm_cover_industrial/residential`, `reanchor_de`), descarga y revision.


## 2026-11-06 — Decisión A para Industrial + notebook v12 (completar cuotas con la reserva)
- Evidencia v11 (polígonos reales, PBF Geofabrik 2026-11-05): cobertura OSM industrial ≥ 0,50 en el centro ORIGINAL: 12/20 aceptados y 0/16 rechazados; el re-anclaje no sumó aceptados y sí 2 rechazados. n=36, umbral fijado con las mismas revisiones (no es validación independiente). El usuario eligió **A**: solo filtro, sin re-anclar. `reanchor` queda en config y en `reanchor.py` como respaldo, sin uso por ahora.
- Código nuevo `src/argentina_patches/completar.py`: `estado_cuotas`, `plan_reserva` (solo lectura), `cargar_reserva` (rondas; tope provincial + sin solape de huellas con las 10 clases; escena por Earth Engine), `seleccion_industrial_filtrada` y `preparar_reserva_industrial` (respaldo en `selection/backups/*.pre_v12.csv`; conserva filas ligadas al manifiesto; 10 km también entre regiones). Tests: `tests/test_completar.py` (9).
- Notebook `ee-argentina-regional-v12-completar-cuotas.ipynb` (reemplaza a v10 para lo que resta): compuertas `CONFIRMAR_RESERVA_INDUSTRIAL`, `CONFIRMAR_CARGA`, `CONFIRMAR_DESCARGA`; repetible por rondas; visor con cobertura OSM industrial y polígono OSM.
- Ensayo local con datos reales copiados y EE/descargas simulados: 444 → 488 filas en dos rondas, 0 solapes, manifiesto real intacto. Real EE no probado.
- Hallazgo del ensayo: la reserva filtrada de **Litoral × Industrial** quedó en 9 (10 km + tope 10 por provincia + concentración en Santa Fe); alcanza la cuota solo si se aceptan los 9. Posible escasez a reportar (como Litoral × SeaLake).

- v12 (ajuste): `completar.ronda()` une carga de reserva + descarga en una sola llamada reanudable; el visor (celda 9) tiene el botón «Siguiente ronda» con casilla «Confirmo» (sin marcar solo muestra el plan) y la celda 6 hace lo mismo con `CONFIRMAR_CARGA` / `CONFIRMAR_DESCARGA`. Cada ronda con carga copia el manifiesto a `backups/patch_manifest.pre_ronda_<fecha>.csv`. Ensayo local con datos reales copiados y EE simulado: 3 rondas seguidas desde el botón, 0 solapes, manifiesto real intacto. Test nuevo en `tests/test_completar.py`.

- v12 (diagnóstico): `completar.diagnostico_reserva()` y tabla en la celda 5 (reserva en archivo, ya cargadas, bloqueadas por tope o solape, utilizables). **Corrección de una cifra mía:** los «166 pasantes» de Litoral × Industrial eran candidatos con cobertura OSM ≥ 0,50 sin exigir WorldCover construido ≥ 0,50; con todos los criterios (WorldCover, polígono ≥ 300 m, cobertura) son 44, de los cuales 28 quedan a ≥ 10 km de los Industrial vigentes (24 Santa Fe, 2 Entre Ríos, 2 Chaco) y el máximo de sitios separados 10 km entre sí es ~13 (sin tope provincial). Buenos_Aires: 119 → 45 → máx. ~19.


## 2026-11-06 (noche) — Litoral × Industrial sin distancia mínima + exploración water=lagoon para Litoral × SeaLake
- **Decisión del usuario:** ignorar los 10 km entre parches de Litoral × Industrial. Config 0.6.3 (respaldo `config/project.v0.6.2.yaml`): `sampling.min_center_distance_km_overrides: {"Litoral/Industrial": 0}`; `config.distancia_minima_km()`; `seleccionar_combo` la usa; `final.control_calidad_final(..., distancias=)` acepta la excepción (al ensamblar v4 hay que pasarla y declararla en la tarjeta del dataset). Se mantiene la prohibición de solape de huellas de 640 m con cualquier parche vigente. Riesgo declarado: parches de una misma zona industrial pueden ser casi redundantes.
- **Efecto medido sobre los datos reales (solo lectura):** Litoral × Industrial cumple todos los criterios en 44 candidatos (Santa Fe 35, Entre Ríos 5, Chaco 3, Corrientes 1); 7 solapan con parches vigentes; libres: 37 (SF 32, ER 2, Chaco 2, Corrientes 1). Sin distancia mínima la reserva propuesta sube de 9 a 15, pero la **utilizable sigue en 9**; el techo es ~11 (Santa Fe ya tiene 4 aceptados y el tope es 10 → +6; el resto de las provincias aporta 5). Es decir: el límite real es el tope provincial de Santa Fe y el pool chico fuera de Santa Fe, no los 10 km. Palancas posibles (no aplicadas): tope de Santa Fe para Industrial (como Highway), bajar `osm_min_cover`, o declarar cuota menor.
- `completar.preparar_reserva_industrial(..., rehacer=True)` y flag `REHACER_RESERVA_INDUSTRIAL` en v12 (celda 4): regenera la reserva tras cambiar la configuración, guardando antes `pre_rehacer_<fecha>.csv`; v12 exige config ≥ 0.6.3.
- **Nuevo `src/argentina_patches/lagunas.py` + `notebooks/ee-argentina-regional-v13-sealake-lagunas.ipynb` (informe en seco):** lee polígonos `natural=water` del PBF, filtra `water=lagoon` (editable), ancla en el polo de inaccesibilidad (`polylabel`), prefiltra por radio inscrito ≥ 250 m (solo eficiencia), mide WorldCover agua ≥ 0,90 en la huella exacta y estima la reserva utilizable (10 km a SeaLake vigentes, tope 10, sin solape). Escribe solo en `availability/v13/`; no toca manifiesto ni `selection/`. Tests: `tests/test_lagunas.py` (4). Ensayado solo con polígonos sintéticos y EE simulado; PBF y EE reales no probados.


## 2026-11-06 (noche, 2) — Candidatos manuales (sitios elegidos con Google Maps)
- **Pedido del usuario:** usar 6 sitios elegidos a mano. Lago Esteros del Iberá con fecha de NDVI bajo; Ituzaingó y Corrientes aceptadas aunque incumplen la distancia mínima de 10 km (9,7 km al Iberá y 1,06 km a `Litoral_SeaLake_0008`); fuente Google Maps. Interpretación: «aceptar» = admitir los sitios con la excepción `distancia_min` registrada; **no** se marcan `accepted` sin que el usuario vea la imagen en el visor. Mar Chiquita (Córdoba) queda `activo=no` por estar fuera de Litoral.
- **Código:** `src/argentina_patches/manuales.py` (`leer_manuales`, `evaluar_manuales`, `elegir_escena_manual`, `incorporar_manuales`, `reintentar_otra_fecha`, `leer_asignados`, `parches_con_excepcion`); `ee_ops.opciones_escena(..., con_ndvi=True)`; `final.control_calidad_final(..., pares_exentos=)`. Tests: `tests/test_manuales.py` (9). Doc: `docs/CANDIDATOS_MANUALES.md`.
- **Datos:** `data/metadata/manuales/candidatos_manuales.csv` (La Capital Industrial, Gral. López, Iberá `ndvi_bajo`, Ituzaingó y Corrientes con `distancia_min`, Mar Chiquita inactivo).
- **v12:** nueva celda 6 (evaluar/incorporar manuales con `CONFIRMAR_MANUALES`, `REINTENTAR_OTRA_FECHA`), visor con «ORIGEN MANUAL», resumen de manuales. Las celdas siguientes se corrieron un lugar (ronda = 7, visor = 10).
- **Ensayo local** (datos reales copiados, EE simulado): los 5 sitios activos pasan la evaluación; con ellos Litoral × SeaLake quedaría en 18 de 18 si se aceptan los 4 SeaLake. No probado con Earth Engine real.
- **Pendiente al ensamblar v4:** declarar en la tarjeta del dataset los parches manuales y las excepciones, y pasar `pares_exentos` al QC final.


## 2026-11-07 — Decisión sobre los 3 Industrial del piloto
- El usuario decidió **mantener como aceptados** `Buenos_Aires_Industrial_0002`, `Litoral_Industrial_0004` y `Litoral_Industrial_0005` (que el asistente había visto como posiblemente mixtos). No se reabren ni se reponen; sin cambios en el manifiesto ni en `review.csv`. Estado a esa fecha: 381 aceptados, todas las cuotas completas (Litoral × SeaLake 18, excepción declarada).


## 2026-11-07 — Ensamblado de dataset_argentina_v4 (preparación; exportación pendiente en Colab)
- Con los `.tif` subidos se verificó en local: 381 aceptados, 0 faltantes, **0 hashes distintos** (S2 y etiqueta), estructura 13 bandas `uint16` 64×64 y etiqueta 1 banda `uint8`; los 183 parches de v3 son **idénticos** (mismos hashes, clase y coordenadas); 198 parches nuevos.
- `final.py`: `exportar_aceptados(..., manuales=)` agrega al índice `label_source`, `label_year`, `osm_tag`, `selection_rank`, `selection_method`, `manual_site`, `manual_exceptions`; `tarjeta_dataset` rehecha para 10 clases (fuente y criterio por clase desde la config, excepciones de distancia y de tope, sitios manuales con sus excepciones, limitaciones por clase, definición de Industrial con cuántos parches pasaron cada filtro: 5 piloto / 16 con polígono ≥ 300 m / 19 de la reserva final con cobertura OSM ≥ 0,50); `tablas_resumen` con columna `manuales`; nuevas `distancias_config`, `comparar_con_version`, `verificar_archivos`. Tests en `tests/test_final.py` (10).
- `notebooks/ee-argentina-regional-v14-ensamblado-v4.ipynb`: verificación de archivos, comparación con v3, QC final (excepciones: `Litoral/Industrial` 0 km y manuales `distancia_min`), tablas, hojas de contacto y mapa, exportación con compuerta `CONFIRMAR_EXPORT` (False) que muestra la ficha antes de copiar, verificación post-export. Ensayado en una copia con datos reales: export completo (762 archivos), hashes OK, los 183 de v3 dentro de v4 con los mismos hashes; el proyecto real no se tocó (no existe `data/processed/dataset_argentina_v4` todavía).
- Pendiente: ejecutar v14 en Colab con `CONFIRMAR_EXPORT = True`; comparación de rangos de banda con EuroSAT para las clases nuevas (mismo procedimiento de v5); evaluar el modelo por región y clase sin ajustar umbrales con esos resultados.


## 2026-11-07 (tarde) — Se reabre y acepta Litoral_SeaLake_0014; se agrega a dataset_argentina_v4 (excepción única autorizada)
- **Decisión del usuario:** criterio de SeaLake acordado: se acepta el parche si el cuerpo de agua sigue ocupando el parche aunque esté cubierto (camalotes) o turbio; se rechaza si está seco o hay tierra. Con ese criterio `Litoral_SeaLake_0014` (rechazado antes como `mixed_cover`, «cubierto de camalotes») pasa a **aceptado** (`reason = ok`, revisor A, 2026-11-07T11:35:25). La decisión anterior queda en `review.csv` (historial).
- **Comprobaciones previas:** Formosa (0 SeaLake aceptados), a 388 km del SeaLake más cercano, sin solape de huella, tope provincial respetado, hashes de `data/raw` OK, fracción WorldCover 0,944.
- **Efecto:** Litoral × SeaLake pasa de 18 a **19** aceptados (la cuota reconocida sigue en 18; la ficha lo aclara). Manifiesto: 382 aceptados, 72 rechazados, 31 `superseded`. Copias previas en `data/metadata/backups/patch_manifest.pre_reabrir_0014_20261107_113525.csv` y `review.pre_reabrir_0014_20261107_113525.csv`.
- **v4 modificado, UNA sola vez y por permiso expreso del usuario** («solo por esta vez»): `final.agregar_parche_a_version(..., autorizado=True)` copió los 2 GeoTIFF del parche (hash verificado), comprobó que el resto del índice era idéntico antes de escribir, y reescribió `index.csv` (382 filas) y `DATASET_CARD.md`. Copias de los anteriores en `data/processed/_backups/dataset_argentina_v4_pre_SeaLake_0014/`. Cambios de la ficha: 381→382 parches, SeaLake Litoral 18→19 y la nota de la cuota reconocida. **No se cambió la declaración de `Litoral_SeaLake_M02`** (ni se creó otra versión de v4, por decisión del usuario). Verificación: 382 en el índice = 382 aceptados; 764 `.tif` con hash OK; los 183 de v3 idénticos; QC final ok; ficha idéntica a regenerarla con el código.
- **Para replicar en Drive:** subir `patch_manifest.csv`, `review.csv`, `dataset_argentina_v4/index.csv`, `dataset_argentina_v4/DATASET_CARD.md` y `dataset_argentina_v4/Litoral/SeaLake/Litoral_SeaLake_0014.tif` y `Litoral_SeaLake_0014_mb.tif`.
- Tests: `tests/test_final.py` (13): la función exige `autorizado=True` y `backup_dir`, no toca el resto del índice y aborta si el índice previo no coincide.


## 2026-11-07 (tarde, 2) — Subconjunto de sensibilidad SeaLake «sin agua abierta visible» (registrado antes de evaluar)
- A pedido del usuario se fija, **antes de evaluar el modelo**, el subconjunto de SeaLake cuya imagen 2024 casi no muestra agua libre: `fraccion_ndwi_positivo < 0,5` con NDWI = (B3 − B8)/(B3 + B8) sobre los 64×64 píxeles del `.tif` de v4. Resultado: **11 de 39 SeaLake** (Buenos_Aires 6/20, Litoral 5/19). Se reporta SeaLake completo y sin el subconjunto; no se ajusta con resultados del modelo.
- Archivos: `docs/SUBCONJUNTOS_SENSIBILIDAD.md`, `docs/subconjunto_sealake_sin_agua_abierta_visible.csv`; código `src/argentina_patches/sensibilidad.py` (+ `tests/test_sensibilidad.py`, 2 tests). **No modifica v4.**
- Un solo caso cercano al umbral (`Buenos_Aires_SeaLake_0017`, 0,448); ninguno entre 0,45 y 0,65.


## 2026-11-07 (tarde, 3) — Compatibilidad EuroSAT-MS ↔ dataset_argentina_v4 (notebook v15 = v5 reutilizado)
- `notebooks/ee-argentina-regional-v15-compatibilidad-eurosat-v4.ipynb`: el notebook v5 sirvió casi tal cual (usa `compat.py`, genérico por clase). Cambios: lee `dataset_argentina_v4`; espectros en grilla 2×5; chequeos repetidos **solo con las 5 clases nuevas**; celda 4b con SeaLake completo / con / sin «agua abierta visible» (subconjunto fijo); guarda figuras y tablas en `outputs/reports/compat_v4/`. Sin código nuevo en `compat.py`.
- Ejecutado en local con los datos reales (EuroSAT-MS train, 150 por clase, y los 382 parches de v4). Resultados: forma, `class_id`, B1/B9/B10 (medianas 1316/1349, 718/728, 12/12), orden de bandas y «remuestreo no es vecino más cercano» → OK. **ATENCIÓN persistente:** nitidez de bandas de 20 m ×1,76 respecto de EuroSAT (×1,89 solo en las clases nuevas); σ gaussiano que la igualaría ≈ 0,9 px a 20 m (a 60 m la búsqueda llega al tope de 1,5: estimación inestable). Solo en las 5 clases nuevas la mediana de B10 queda marcada (EuroSAT 10, Argentina 13 DN: diferencia absoluta mínima). Normalización: (media_Arg − media_Euro)/std_Euro ≤ 0,14 en todas las bandas salvo B10 (0,32).
- Por clase (SMD): Highway, Industrial y River cercanas a EuroSAT (|SMD| ≤ 0,6); Residential algo más brillante (0,4–1,0); SeaLake más brillante en rojo/NIR (0,4–0,9). Ese desvío de SeaLake viene casi todo de los 11 parches «sin agua abierta visible»: SMD máximo 2,12 (B8 = 1,97) frente a 0,70 en los 28 con agua abierta visible; NDVI mediano −0,25 (EuroSAT), −0,17 (con agua abierta), +0,14 (sin). Descriptivo: el subconjunto no se modifica.
- Conclusión práctica: no hay desajuste de escala ni de orden de bandas; el único sesgo de preprocesamiento es el ya conocido (nitidez de 20/60 m): conviene evaluar el modelo también con las bandas suavizadas (celda 10, `sensibilidad_suavizado_v4.npz`).
