# Detección de fugas en redes de agua potable: prueba de concepto (TA2)

Prueba de concepto de la arquitectura de la Tarea Académica 1 (Arquitectura de Software). Un simulador de nodos de medición publica presión y caudal por MQTT en AWS IoT Core. Una función Lambda guarda las mediciones y registra una alerta de posible fuga cuando un nodo tiene 3 mediciones consecutivas por debajo del umbral de presión.

Autoras: Valeria Maryel Ruiz Miranda y Ximena Guadalupe Guzmán Lúcar.

## Qué incluye

| Archivo | Descripción |
|---|---|
| `simulador_nodos.py` | Simulador de 8 nodos (nodo01 mide presión y caudal; los demás, solo presión). Modo normal, fuga puntual y pruebas automáticas. |
| `lambda_function.py` | Función Lambda `detector_fugas_g9`: guarda mediciones y registra alertas. |
| `analizar_resultados.py` | Analiza las pruebas automáticas (detección, latencia, duplicadas, falsas). |
| `resultados/` | Resultados de la corrida de 100 pruebas. |

## Arquitectura de la POC

```
Simulador de nodos --MQTT/TLS--> AWS IoT Core --regla--> Lambda --> DynamoDB
   (certificado X.509)       fugas/sector01/nodoXX    detector_fugas_g9   Mediciones_g9
                                                                         Alertas_g9
```

- Región de AWS: `eu-central-1` (Fráncfort).
- Tópicos: `fugas/<sector>/<nodo>`, una medición por nodo cada 5 s.
- Regla de IoT Core `regla_fugas_g9`: `SELECT * FROM 'fugas/#'`, con acción Lambda.
- Tablas DynamoDB con clave de partición `sector_id` (cadena) y de ordenación `timestamp` (número, en milisegundos): `Mediciones_g9` y `Alertas_g9`.
- Regla de detección: un nodo genera una alerta cuando sus 3 últimas mediciones tienen presión menor que 3.0 bar. No se repite la alerta mientras el nodo siga en anomalía.
- La función Lambda corre con Python 3.14. Las variables `TABLA_MEDICIONES`, `TABLA_ALERTAS` y `UMBRAL_PRESION` son opcionales (valores por defecto en el código).

## Requisitos

- Python 3 y la librería `paho-mqtt` (`python -m pip install paho-mqtt`).
- Una cuenta de AWS con un objeto de IoT Core, su certificado activo y una política que permita conectar, publicar y suscribirse.
- Los certificados **no están en este repositorio**. Guárdalos en una carpeta `certs/` con estos nombres:
  - `certs/certificado.pem.crt`
  - `certs/clave_privada.pem.key`
  - `certs/AmazonRootCA1.pem`
- Edita la constante `ENDPOINT` de `simulador_nodos.py` con el punto de enlace de datos de tu cuenta.

## Cómo reproducir

1. Despliega `lambda_function.py` como función Lambda, crea las dos tablas y la regla de IoT Core indicadas arriba.
2. Prueba sin fuga: `python simulador_nodos.py`. Los mensajes deben verse en el cliente de prueba de MQTT (suscripción a `fugas/#`) y llenar `Mediciones_g9`.
3. Prueba con una fuga puntual: `python simulador_nodos.py --fuga nodo04 --inicio 30`. Debe aparecer una alerta de `nodo04` en `Alertas_g9`.
4. Pruebas automáticas (poco más de 1 hora para 100 pruebas):
   `python simulador_nodos.py --pruebas 100 --calma 2`
   Genera `pruebas.csv` y `resumen_simulacion.txt`.
5. Exporta `Alertas_g9` a CSV desde la consola de DynamoDB y guárdalo como `alertas.csv`, junto a `pruebas.csv` (por ejemplo, en `resultados/`).
6. Analiza: `python analizar_resultados.py resultados/pruebas.csv resultados/alertas.csv`

Antes de una corrida larga conviene sincronizar la hora del equipo, porque la latencia compara el reloj de AWS con el del equipo.

## Resultados de la corrida de 100 pruebas (simuladas)

- Fugas detectadas: 100 de 100.
- Alertas dentro de 60 s: 100 de 100.
- Latencia (s): mínima 5.14, mediana 10.20, promedio 10.38, máxima 15.83.
- Alertas duplicadas: 0.
- Alertas falsas: 0, con 82 picos transitorios aislados inyectados.
- Con 100 aciertos de 100, la tasa real de éxito es de al menos 97 % (confianza de 95 %).

## Limitaciones

- Los eventos son simulados. El umbral de 3.0 bar y los valores de presión y caudal son supuestos, y deben validarse con datos reales.
- La latencia se mide hasta el registro de la alerta en `Alertas_g9`. No incluye el panel del operador ni el envío de notificaciones (SNS), que no se implementaron.
- Se probó un solo sector con 8 nodos, dentro del rango de 6 a 10 nodos del escenario.
- Para simplificar la POC, la política de IoT permite todos los recursos y la Lambda usa un rol con permisos amplios. En un entorno real se restringirían por dispositivo, tópico y tabla (iteración 2 del ADD, solo documentada).
- No se implementó el almacenamiento local ni la sincronización del nodo, ni el control de acceso del panel (Cognito y API Gateway).
