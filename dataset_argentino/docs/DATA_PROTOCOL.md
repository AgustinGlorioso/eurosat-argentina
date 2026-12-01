# Protocolo de datos

## Diseño de muestra
Unidad: parche de 64×64 píxeles Sentinel-2 a 10 m nominales (aprox. 640×640 m). Cada muestra tiene una sola clase objetivo asignada mediante una fuente de cobertura terrestre y validación humana.

## Regiones
- `Buenos_Aires`: pendiente de fijar el polígono exacto (recomendación inicial: provincia de Buenos Aires).
- `Litoral`: pendiente de listar provincias y fijar la geometría exacta.
Guardar geometría/asset/versión y fecha en el reporte.

## Cuotas
Objetivo configurable: 100 muestras aceptadas por clase y región. No equivale a 100 en total. Con 10 clases y dos regiones serían hasta 2.000 parches; la propuesta inicial habla de 200–300 muestras y clases representables de forma confiable. Por eso debe confirmarse con el profesor si el objetivo de 100 es por clase total, por clase-región, o solo para un subconjunto de clases. No forzar las 10 clases si las fuentes no las permiten etiquetar fiablemente.

## Etiquetado
La etiqueta automática se deriva de MapBiomas Argentina Collection 2, pero debe verificarse la leyenda y los códigos de la versión exacta. El mapeo inicial `Forest: [3]` del notebook es solo una hipótesis de implementación y no prueba por sí mismo que ese código abarque todas las coberturas forestales mencionadas en la propuesta.

## Sentinel-2
- Colección usada actualmente: `COPERNICUS/S2_HARMONIZED`.
- La selección por `CLOUDY_PIXEL_PERCENTAGE` es una métrica de escena y no sustituye una máscara de nubes/sombras a nivel de píxel.
- Confirmar que la escena cubra todo el parche.
- Verificar escalado de reflectancia, valores faltantes, saturación y consistencia temporal.
- Verificar el orden de bandas del EuroSAT-MS concreto utilizado para entrenar. No asumir que el orden de la lista de bandas actual es correcto.

## Independencia de evaluación
Las muestras argentinas deben reservarse para evaluación externa. Si se realiza fine-tuning como experimento secundario, separar explícitamente un subconjunto de adaptación y otro de evaluación, sin reutilizar las mismas muestras para ambas funciones.
