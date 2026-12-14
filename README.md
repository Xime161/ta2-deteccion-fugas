# Detección de fugas en redes de agua potable: prueba de concepto (TA2)

Prueba de concepto de la arquitectura diseñada con ADD 3.0 en la Tarea Académica 1 (Arquitectura de Software, PUCP). Un simulador de nodos de medición publica presión y caudal por MQTT en AWS IoT Core. Una función Lambda guarda las mediciones y registra una alerta de posible fuga cuando un nodo tiene 3 mediciones consecutivas fuera de umbral. Un panel web muestra las alertas y permite al administrador cambiar los umbrales.

Autoras: Valeria Maryel Ruiz Miranda y Ximena Guadalupe Guzmán Lúcar (grupo 9).

- Iteración 1 (rendimiento): detección y visualización de fugas. Driver principal: QA-1.
- Iteración 2 (seguridad): autenticación con Cognito, autorización por rol, umbrales en DynamoDB y auditoría. Driver principal: QA-3.

## Contenido

| Archivo o carpeta | Descripción |
|---|---|
| `simulador_nodos.py` | Simulador de 8 nodos (nodo01 mide presión y caudal; los demás, solo presión). Modo normal, fuga puntual y pruebas automáticas. |
| `lambdas/detector_fugas_g9/lambda_function.py` | Lambda de detección (versión desplegada). Lee los umbrales de `Configuracion_g9` en cada mensaje, con respaldo en variables de entorno, y evalúa presión y caudal. |
| `lambdas/detector_fugas_g9/lambda_function_iteracion1.py` | Versión de la iteración 1, con umbral de presión fijo. Es la que se usó en la corrida de 100 pruebas de `resultados/`. |
| `lambdas/leer_alertas_g9/lambda_function.py` | Lambda de `GET /alertas`: devuelve las últimas 25 alertas del sector. |
| `lambdas/config_umbral_g9/index.mjs` | Lambda de `GET /umbral` y `PUT /umbral` (Node.js). Solo el grupo `administrador` puede cambiar umbrales; cada intento se registra en `Auditoria_g9`. |
| `panel_g9.html` | Panel del operador: inicio de sesión con Cognito, alertas cada 2 s y cambio de umbrales para el administrador. |
| `analizar_resultados.py` | Analiza las pruebas automáticas (detección, latencia, duplicadas, falsas). |
| `qa1_panel.py`, `INICIAR_QA1.bat`, `LEEME_QA1.txt`, `panel_g9_qa1.html` | Prueba de QA-1 de extremo a extremo. `panel_g9_qa1.html` es una copia del panel con atributos para identificar las filas. |
| `qa3.py` | Prueba de QA-3: un operador intenta cambiar el umbral 100 veces. |
| `resultados/corrida_08dic/` | Corrida de 100 pruebas del 8/12 con la Lambda de la iteración 1 (latencia hasta `Alertas_g9`). |
| `resultados/corrida_13dic/` | Corrida de 100 pruebas del 13/12 con la Lambda actual (presión y caudal). |
| `resultados/qa1_panel/` | Los dos lotes de 50 de la prueba de QA-1 hasta el panel (14/12). |

## Arquitectura de la PoC

```
Simulador --MQTT/TLS--> AWS IoT Core --regla_fugas_g9--> detector_fugas_g9 --> Mediciones_g9, Alertas_g9
(X.509)                 fugas/sector01/nodoXX                 |  GetItem
                                                              v
                                                       Configuracion_g9

Panel web --HTTPS + JWT--> API Gateway (autorizador Cognito) --> leer_alertas_g9  --> Alertas_g9
                                                             --> config_umbral_g9 --> Configuracion_g9, Auditoria_g9
```

- Región de AWS: `eu-central-1` (Fráncfort).
- Tópicos: `fugas/<sector>/<nodo>`, una medición por nodo cada 5 s.
- Regla de IoT Core `regla_fugas_g9`: `SELECT * FROM 'fugas/#'`, con acción Lambda.
- `Mediciones_g9` y `Alertas_g9`: clave de partición `sector_id` (cadena) y de ordenación `timestamp` (número, en ms).
- `Configuracion_g9`: clave `parametro` (cadena); el elemento `umbral_presion` guarda `umbral_presion_bar` y `umbral_caudal_ls`.
- `Auditoria_g9`: clave de partición `usuario` y de ordenación `timestamp`; guarda fecha, acción, resultado y detalle.
- Regla de detección: alerta cuando las 3 últimas mediciones de un nodo tienen presión menor que el umbral (3.0 bar) o caudal mayor que el umbral (14 L/s, solo nodo01). No se repite mientras el nodo siga en anomalía.
- Cognito: grupos `operador` y `administrador`. API Gateway rechaza las peticiones sin token válido con 401; `config_umbral_g9` responde 403 si el usuario no es administrador.

## Requisitos

- Python 3 y `paho-mqtt` (`python -m pip install paho-mqtt`). La prueba de QA-1 usa además `playwright`.
- Una cuenta de AWS con un objeto de IoT Core, su certificado activo y una política que permita conectar, publicar y suscribirse.
- Los certificados **no están en este repositorio**. Guárdalos en una carpeta `certs/` con estos nombres:
  - `certs/certificado.pem.crt`
  - `certs/clave_privada.pem.key`
  - `certs/AmazonRootCA1.pem`
- Completa los datos de tu cuenta, que en el repositorio aparecen como marcadores `<...>`:
  - `ENDPOINT` en `simulador_nodos.py`.
  - `CLIENT_ID` y `API_BASE` en `panel_g9.html` y `panel_g9_qa1.html`.
  - `CLIENT_ID` y `API_URL` en `qa3.py`.

## Cómo reproducir

1. Crea las tablas, la regla de IoT Core y las tres funciones Lambda con el código de `lambdas/`. `detector_fugas_g9` y `leer_alertas_g9` están en Python; `config_umbral_g9`, en Node.js (módulo ES, handler `index.handler`).
2. Crea el grupo de usuarios de Cognito con los grupos `operador` y `administrador`, y la API REST con `GET /alertas`, `GET /umbral` y `PUT /umbral` protegidas por el autorizador de Cognito.
3. Prueba sin fuga: `python simulador_nodos.py`. Los mensajes deben verse en el cliente de prueba de MQTT (suscripción a `fugas/#`) y llenar `Mediciones_g9`.
4. Prueba con una fuga puntual: `python simulador_nodos.py --fuga nodo04 --inicio 30`. Debe aparecer una alerta de `nodo04` en `Alertas_g9` y en el panel.
5. Pruebas automáticas hasta DynamoDB (poco más de 1 hora para 100 pruebas):
   `python simulador_nodos.py --pruebas 100 --calma 2`, luego exporta `Alertas_g9` a `alertas.csv` y ejecuta
   `python analizar_resultados.py resultados/pruebas.csv resultados/alertas.csv`.
6. QA-1 hasta el panel: ejecuta `INICIAR_QA1.bat` (instrucciones en `LEEME_QA1.txt`).
7. QA-3: `python qa3.py --usuario <operador>`. Pide la contraseña por teclado y no la guarda.

Antes de una corrida larga conviene sincronizar la hora del equipo, porque la latencia compara el reloj de AWS con el del equipo.

## Resultados

Corridas de 100 pruebas, latencia hasta `Alertas_g9`:

| Corrida | Lambda | Detectadas en ≤ 60 s | Latencia mín. / mediana / prom. / máx. (s) | Picos transitorios |
|---|---|---|---|---|
| 8/12 (`corrida_08dic`) | Iteración 1 (solo presión) | 100 de 100 | 5.14 / 10.20 / 10.38 / 15.83 | 82 |
| 13/12 (`corrida_13dic`) | Actual (presión y caudal) | 100 de 100 | 4.48 / 8.70 / 8.72 / 9.50 | 67 |

En la corrida del 13/12, 88 fugas se detectaron primero por caudal en nodo01, 11 por ambos criterios y 1 por presión.

QA-1 hasta el panel (dos lotes de 50, con la seguridad activa):

- Fugas visualizadas en el panel en 60 s o menos: 100 de 100.
- Latencia (s): mínima 7.08, mediana 11.39, promedio 11.47, P95 12.32, máxima 12.58.

QA-3 (iteración 2):

- 100 de 100 intentos de `operador1` rechazados con 403 y umbral sin cambios (3 bar).
- 100 registros `RECHAZADO_403` en `Auditoria_g9`.
- Sin token, API Gateway responde 401.

## Limitaciones

- Los eventos son simulados. Los umbrales y los valores de presión y caudal son supuestos y deben validarse con datos reales. No se probaron sensores físicos ni conectividad 4G.
- Se probó un solo sector con 8 nodos, dentro del rango de 6 a 10 nodos del escenario.
- No se implementaron el almacenamiento local con reenvío del nodo, las notificaciones (SNS) ni el histórico (S3, Firehose, Athena, QuickSight).
- La política de IoT y los roles de las Lambdas tienen permisos amplios. El mínimo privilegio y los registros de acceso de API Gateway quedaron diseñados pero no se implementaron por falta de permisos en la cuenta compartida.
