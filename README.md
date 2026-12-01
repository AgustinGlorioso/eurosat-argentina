# De Europa a Argentina: clasificación de cobertura del suelo con Sentinel-2

¿Un modelo entrenado con imágenes satelitales de Europa sigue funcionando en Argentina? Entrenamos CNN propias y RegNet con *transfer learning* sobre **EuroSAT** (10 clases, 13 bandas de Sentinel-2) y los evaluamos, sin reentrenar, sobre un **dataset argentino que armamos nosotros** con Google Earth Engine.

Lucas Bircher y Agustín Glorioso

## Resultados

| | Europa (test EuroSAT) | Argentina | Buenos Aires | Litoral |
|---|---:|---:|---:|---:|
| Azar (clase más frecuente) | 11,5 % | 10,6 % | | |
| Ensamble de CNN propias | 98,6 % | 64,4 % | 70,6 % | 58,8 % |
| Ensamble de RegNet (fine-tune) | 99,0 % | 69,1 % | 73,9 % | 64,8 % |
| **Modelo final (CNN + RegNet)** | **99,1 %** | **67,0 %** | **72,2 %** | **62,3 %** |

Exactitud sobre 2 713 parches de test de EuroSAT y 379 parches argentinos. El modelo final se eligió mirando **solo la validación de EuroSAT**; por eso no es el mejor en Argentina, y así debe ser: Argentina se usa únicamente para reportar.

**Lo que encontramos:**

- **Europa está resuelto; Argentina no.** La caída es de más de 30 puntos.
- **El problema es el dominio, no la red.** El agua y lo urbano transfieren bien (F1 de 0,87 a 0,95), pero la vegetación falla (cultivo permanente 0,13; pastura y vegetación herbácea ≈ 0,33): cambia la firma espectral.
- **Qué ayudó:** *transfer learning* (≈ +7 puntos sobre la CNN), aumentación espectral (≈ +3 puntos en la CNN) y ensambles de 5 semillas.
- **Sobreconfianza.** En Argentina el modelo dice ≈ 84 % de confianza y acierta ≈ 69 %. Ajustar una temperatura en Europa no lo corrige. La entropía de las predicciones sí ayuda a detectar en qué casos no confiar (AUROC de hasta 0,80 con el ensamble de CNN).
- **Con un poco de dato local mejora.** El ajuste fino con parches de una región sube la otra entre 7 y 8 puntos, a costa de olvidar parte de Europa (análisis aparte, fuera del modelo final).

## El dataset argentino

![Parches del dataset argentino por región y clase](dataset_argentino/outputs/reports/final_v4/mapa_final.png)

- **Formato idéntico a EuroSAT:** parches de 64×64 píxeles con las 13 bandas de Sentinel-2 (10 m por píxel), de las cuatro estaciones de 2024.
- **Dos regiones** con geometrías explícitas y versionadas: Buenos Aires y Litoral.
- **Etiquetas candidatas** de MapBiomas Argentina, OpenStreetMap y ESA WorldCover, con **revisión humana de cada parche** (se rechazaron por mezcla de coberturas, bruma o etiqueta incorrecta).
- **Control de calidad:** máscara de nubes con Cloud Score+, homogeneidad de la etiqueta, distancia mínima de 10 km entre parches y chequeo de compatibilidad espectral con EuroSAT.
- **20 parches por clase y región**, salvo las clases donde no había cobertura suficiente (cultivo permanente en Buenos Aires y lagunas en el Litoral), que se reportan como escasez en lugar de relajar los criterios.

El pipeline de extracción es reanudable e idempotente, guarda la trazabilidad de cada parche (coordenadas, fecha e ID de la escena, fuente de la etiqueta, motivo de rechazo) y tiene tests automáticos.

## Estructura

```
Resumen.ipynb              Informe completo: datos, modelos, resultados, calibración y ajuste fino
notebooks/                 Los experimentos, en orden: EDA, CNN, RegNet, aumentación, ensambles, calibración y ajuste fino
resultados/                Tablas de métricas (ensambles, por clase, calibración, ajuste fino)
dataset_argentino/
├── notebooks/             Las 20 iteraciones de la extracción en Colab, del primer prototipo al dataset final
├── src/argentina_patches/ Pipeline de extracción con Earth Engine (selección, descarga, QC, revisión, exportación)
├── tests/                 Tests del pipeline (pytest)
├── config/project.yaml    Parámetros de extracción
├── geometries/regions_v2/ Polígonos de las regiones de muestreo
├── docs/                  Protocolo de datos, criterios de selección e historial de versiones del dataset
└── outputs/reports/       Mapa final, embudo de selección y chequeos de compatibilidad con EuroSAT
```

## Los experimentos

Cada notebook de `notebooks/` responde una pregunta y guarda sus resultados para el siguiente:

| Notebook | Pregunta |
|---|---|
| `01_eda_eurosat`, `02_eda_argentina` | ¿Cómo son los datos y cuánto se parecen Europa y Argentina? |
| `03_modelo_base`, `04_modelos_nuevos` | ¿Qué CNN propia funciona mejor? Cambios de a uno: BatchNorm, Dropout, promedio global, más o menos filtros |
| `04_regnet` | ¿Ayuda el *transfer learning*? RegNet desde cero, congelada y con fine-tune |
| `05_aumentacion_espectral` | ¿La aumentación espectral mejora la generalización a Argentina? |
| `06_ensamble`, `09_ensamble_final` | Ensambles de 5 semillas y modelo final CNN + RegNet |
| `05_calibracion`, `07_calibracion` | ¿El modelo sabe cuándo se equivoca? Calibración, MC-Dropout e incertidumbre |
| `08_robustez_subgrupos`, `11_analisis_por_region` | Robustez ante imágenes alteradas y resultados por clase, subgrupo y región |
| `10_ajuste_fino_argentina`, `10b_ajuste_fino_regnet` | ¿Cuánto mejora con un poco de dato local? |

## Cómo se armó el dataset

El dataset se construyó por iteraciones, cada una en su propio notebook de Colab en `dataset_argentino/notebooks/`. Cada versión responde a un problema concreto de la anterior:

| Notebooks | Etapa |
|---|---|
| `ee-api-colab-setup` | Prototipo inicial: candidatos con MapBiomas, extracción y visor de revisión manual |
| `v1` – `v2.2` | Prueba en seco, selección balanceada por región, piloto de 5 parches por clase y corrección de la fracción de clase |
| `v3` – `v5` | Lote completo con reposición desde la reserva, ensamblado y primer chequeo de compatibilidad con EuroSAT (5 clases de vegetación) |
| `v6` – `v9` | Las 5 clases restantes (agua, rutas, residencial, industrial): disponibilidad de fuentes, candidatos de OpenStreetMap, selección y piloto |
| `v10` – `v13` | Lotes por clase, reanclaje de Industrial sobre la geometría de OSM, completar cuotas y lagunas del Litoral |
| `v14` – `v15` | Ensamblado del dataset final de 10 clases y compatibilidad espectral con EuroSAT |

El historial detallado de cada versión del dataset está en [`docs/DATASET_CHANGELOG.md`](dataset_argentino/docs/DATASET_CHANGELOG.md).

## Cómo usarlo

**El informe.** [`Resumen.ipynb`](Resumen.ipynb) se puede leer directamente en GitHub con todas sus salidas. Para volver a ejecutarlo hacen falta los datos empaquetados y las predicciones de cada modelo, que no están en el repositorio por su tamaño (≈ 1 GB).

**El pipeline del dataset.**

```bash
cd dataset_argentino
pip install -r requirements.txt
pytest -q tests        # 46 tests; los que necesitan parches descargados se omiten
```

Para extraer parches nuevos hace falta una cuenta de Google Earth Engine: completar el ID del proyecto en `config/project.yaml`.

## Trabajo con agentes de IA

El pipeline del dataset se desarrolló con un agente de código (Claude) bajo reglas explícitas, definidas en [`CLAUDE.md`](dataset_argentino/CLAUDE.md) y [`docs/AGENT_WORKFLOW.md`](dataset_argentino/docs/AGENT_WORKFLOW.md):

- Primero un plan y una prueba en seco; después un piloto chico con revisión humana, y recién entonces la extracción completa.
- Ninguna acción costosa o irreversible sin confirmación.
- Las etiquetas automáticas son candidatas, no verdad: cada parche se revisó a mano.
- Los datos argentinos nunca se usan para tomar decisiones del modelo.

## Stack

Python · PyTorch · torchvision (RegNet-Y 400MF) · scikit-learn · NumPy · pandas · Google Earth Engine · rasterio · Shapely · pyproj · pytest · Google Colab
