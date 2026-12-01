# Disponibilidad de fuentes para SeaLake, River, Highway, Residential e Industrial

Fecha: 2026-11-05. Notebook `ee-argentina-regional-v6-disponibilidad-5-clases.ipynb` (módulo `src/argentina_patches/disponibilidad.py`). Solo lectura: no se descargó ninguna imagen ni se tocó v3. Datos en `data/metadata/availability/` (`ee_celdas.csv`, `osm_conteos.csv`, `eurosat_referencia.csv`, `availability_summary.json`).
Los conteos son **cotas superiores** de candidatos, no de parches aceptables.

## Origen de las clases en EuroSAT (`docs/EuroSAT_paper.pdf`, III-A/B)
Las clases se eligieron por ser visibles a 10 m y estar bien cubiertas por el Urban Atlas europeo; Residential se creó con las clases «urban fabric». Revisión manual de los 27.000 parches. El paper no define «Highway» con precisión.

## Referencia espectral de EuroSAT (300 parches por clase, `train`, semilla 42)
| Clase | Fracción de agua (mediana; q10–q90) | Fracción sin vegetación ni agua (mediana; q90) |
|---|---|---|
| SeaLake | 1,00 (0,95–1,00) | 0,00 |
| River | 0,30 (0,11–0,57) | 0,03 (0,17) |
| Highway | 0,00 (0,00–0,09) | 0,13 (0,57) |
| Industrial | 0,09 (0,02–0,28) | 0,46 (0,68) |
| Residential | 0,00 (0,00–0,07) | 0,18 (0,56) |
| AnnualCrop (control) | 0,00 | 0,28 (0,80) |
Highway y Residential no se distinguen de los cultivos con estos índices: hace falta una fuente externa de etiquetas.

## Earth Engine: bloques de 10,24 km con al menos una celda de 640 m que cumple el umbral
| Capa (umbral de fracción) | Buenos_Aires | Litoral |
|---|---|---|
| WorldCover agua ≥ 0,9 | 355 | 545 |
| JRC GSW agua permanente ≥ 0,9 | 130 | 404 |
| WorldCover agua parcial 0,2–0,6 | 1.354 | 1.561 |
| WorldCover construido ≥ 0,5 | 289 | 411 |
| WorldCover construido ≥ 0,7 | 210 | 250 |
| MapBiomas urbano (24) ≥ 0,5 | 497 | 794 |
Cálculo nuevo, no probado fuera de Colab; los bloques en borde de tesela pueden contarse dos veces.

## OSM (Overpass): elementos por provincia
| Provincia | motorway | trunk+primary (incluye motorway) | industrial | residential | río | lago/embalse | costa |
|---|---|---|---|---|---|---|---|
| AR-B | 2.064 | 16.049 | 3.217 | 7.155 | 2.126 | 472 | 13 |
| AR-C | 686 | 2.020 | 247 | 2.850 | 1 | 14 | 3 |
| AR-E | 14 | 2.577 | 285 | 473 | 2.349 | 307 | 0 |
| AR-H | 0 | 1.156 | 92 | 231 | 534 | 46 | 0 |
| AR-N | 0 | 2.940 | 777 | 803 | 335 | 100 | 0 |
| AR-P | 0 | 563 | 91 | 164 | 402 | 487 | 0 |
| AR-S | 865 | 5.736 | 1.763 | 666 | 2.491 | 153 | 0 |
| AR-W | 0 | 1.114 | 121 | 946 | 1.825 | 105 | 0 |
Una primera corrida dio 0 residenciales en Chaco por tiempo agotado; la celda actual solo acepta un 0 si se repite (`cero_confirmado`).

## Lectura y límites
- Los bloques superan ampliamente 20 en todas las capas, pero cuentan celdas con la fracción mínima, no parches utilizables.
- **Highway:** en el Litoral las autopistas OSM están casi solo en Santa Fe (865 de 879); con el tope provincial de 10, `motorway` solo no llega a 20.
- **SeaLake:** el polígono regional es terrestre; el mar abierto exigiría una región nueva versionada.
- **River / SeaLake:** el agua de WorldCover mezcla ríos anchos, lagunas y orillas; hay que separarlos con OSM.
- **Industrial / Residential:** OSM da polígonos, pero falta su tamaño (un polígono pequeño no llena un parche).

## Decisiones del usuario (2026-11-05)
- **SeaLake sin mar abierto**: se define con lagos, lagunas y embalses; no se crea `regions_v3`. Limitación a declarar en el trabajo: falta el componente marino de la clase de EuroSAT.
- **Highway del Litoral**: si no es posible componerla con 10 de Santa Fe + 10 de Entre Ríos (solo `motorway`), se acepta la opción (c): eximir a Highway del tope provincial, documentado. Se decide con el v7.
- Se pidió el notebook `ee-argentina-regional-v7-candidatos-osm.ipynb` (candidatos reales con OSM + WorldCover; criterios provisionales fijados con EuroSAT). Pendiente de ejecutar.
