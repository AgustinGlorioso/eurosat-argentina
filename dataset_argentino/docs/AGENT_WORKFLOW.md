# Flujo de trabajo con agentes — extracción del dataset argentino

La automatización se plantea como un flujo con un agente coordinador y tareas especializadas, pero las decisiones científicas y la aprobación de extracción siguen bajo control humano. No hace falta desplegar un sistema multiagente complejo para comenzar: Claude puede coordinar tareas secuenciales sobre el mismo workspace.

## Roles sugeridos

### 1. Coordinador / auditor
- Lee la propuesta y el notebook.
- Mantiene una lista de decisiones y preguntas abiertas.
- No edita hasta presentar el plan.
- Integra los resultados de los otros roles y verifica que no contradigan el protocolo.

### 2. Agente de geografía y muestreo
- Define geometrías versionadas de Buenos Aires y Litoral.
- Busca candidatos de forma independiente por región y clase.
- Aplica filtros de homogeneidad, distancia y distribución espacial.
- Informa cuántos candidatos quedan antes de descargar.

### 3. Agente de etiquetas
- Verifica las clases EuroSAT y la leyenda oficial de MapBiomas Argentina Collection 2.
- Propone un mapeo explícito clase EuroSAT → códigos MapBiomas.
- Marca clases no representables de forma fiable; no inventa equivalencias.
- Separa las etiquetas automáticas de la revisión humana.

### 4. Agente de extracción y calidad
- Revisa selección de Sentinel-2, fechas, nubes y bandas.
- Comprueba CRS, tamaño, resolución, valores y máscaras.
- Implementa descarga reanudable y logs por muestra.
- Produce informes y vistas previas.

### 5. Revisor independiente
- Busca errores metodológicos, sesgos geográficos, fuga de datos, errores de bandas y supuestos no documentados.
- No se limita a aprobar el código que produjo otro rol.

## Fases obligatorias

### Fase 0 — auditoría sin modificar
1. Leer `docs/Propuesta.pdf` y el notebook original.
2. Resumir qué hace cada celda.
3. Detectar errores potenciales, parámetros incoherentes y dependencias.
4. Proponer cambios en un plan, sin tocar archivos.

### Fase 1 — decisiones científicas
Resolver y documentar:
- Qué provincias componen Litoral.
- Si 100 imágenes significa 100 por clase total o 100 por clase y por región.
- Qué clases tienen una etiqueta fiable en MapBiomas.
- Umbral de homogeneidad y distancia mínima.
- Año de MapBiomas y ventana temporal de Sentinel-2.
- Cómo se tratarán nubes, sombras, datos faltantes y clases de agua/urbanas.

No ejecutar el lote completo hasta resolver los puntos que cambian el diseño experimental.

### Fase 2 — refactor mínimo
- Añadir `region_id` a cada candidato y al manifiesto.
- Pasar la geometría regional como argumento a la función de búsqueda.
- Iterar sobre `región × clase`, con cuotas independientes.
- Mantener un CSV de candidatos y un manifiesto central de descargas.
- Separar configuración y lógica del código.
- Conservar el notebook original intacto y guardar una versión nueva.

### Fase 3 — piloto
- Ejecutar un dry-run sin descargar.
- Extraer 5–10 parches por clase/región para las clases ya verificadas.
- Comprobar mapas, bandas, metadatos y etiquetas.
- Revisar manualmente muestras válidas, dudosas y descartadas.
- Ajustar el pipeline solo con criterios de calidad previamente definidos, no por el rendimiento del modelo.

### Fase 4 — lote completo
- Extraer hasta 100 muestras aceptadas por clase y región, solo donde exista soporte suficiente.
- Mantener límites de cuota y reintentos.
- No volver a descargar muestras correctas.
- Registrar fallos, clases sin cobertura y razones de descarte.

### Fase 5 — auditoría final
Entregar:
- dataset y manifiesto reproducible;
- mapa de puntos por región y clase;
- tabla de conteos por región/clase/estado;
- reporte de calidad y exclusiones;
- versión del notebook/código, configuración, fechas y fuentes;
- lista de limitaciones.

## Mensaje inicial para Claude
“Leé `CLAUDE.md`, `docs/Propuesta.pdf` y `notebooks/ee-api-colab-setup.ipynb`. En esta primera tarea no edites ni ejecutes descargas. Auditá la propuesta y el notebook celda por celda. Devolveme: (1) resumen del pipeline actual, (2) errores o riesgos concretos, (3) cambios mínimos para separar Buenos Aires y Litoral, (4) decisiones que necesito confirmar, (5) plan de piloto. Citá la celda o fragmento que fundamenta cada hallazgo. Prestá especial atención al orden de las 13 bandas, el umbral de homogeneidad, la máscara de nubes y el mapeo MapBiomas.”
