"""
Lambda de deteccion de fugas (TA2).

La regla de IoT Core envia cada medicion a esta funcion. La funcion:
1. Guarda la medicion en Mediciones_g9.
2. Revisa las ultimas 3 mediciones del mismo nodo.
3. Si las 3 estan por debajo del umbral de presion (anomalia persistente),
   registra una alerta de posible fuga en Alertas_g9.
No repite la alerta mientras el nodo siga en anomalia.
"""

import os #controlar archivos de mi computadora
import time #funciones de tiempo
from decimal import Decimal #para DynamoDB

import boto3 #libreria Amazon AWS
from boto3.dynamodb.conditions import Key 

dynamodb = boto3.resource("dynamodb") #conexion con DynamoDB
t_mediciones = dynamodb.Table(os.environ.get("TABLA_MEDICIONES", "Mediciones_g9")) #si no existe TABLA_MEDICIONES en Lambda, asume Mediciones_g9 por defecto
t_alertas = dynamodb.Table(os.environ.get("TABLA_ALERTAS", "Alertas_g9")) #si no existe TABLA_ALERTAS si no Alertas_g9

UMBRAL_PRESION = Decimal(os.environ.get("UMBRAL_PRESION", "3.0"))  # bar, si no existe UMBRAL_PRESION, asume 3.0
MEDICIONES_CONSECUTIVAS = 3 #medidas seguidas por debajo del umbral para que haya fuga
VENTANA = 40  #ultimas mediciones del sector que se revisan


def es_anomala(item): 
    return item["presion_bar"] < UMBRAL_PRESION #True si la medicion esta por debajo del umbral

def lambda_handler(event, context):
    sector = event["sector_id"]
    nodo = event["nodo_id"]
    ts = int(event["timestamp"])

    medicion = {
        "sector_id": sector,
        "timestamp": ts,
        "nodo_id": nodo,
        "presion_bar": Decimal(str(event["presion_bar"])),
    }
    if "caudal_ls" in event: #nodo de entrada?
        medicion["caudal_ls"] = Decimal(str(event["caudal_ls"])) #añade al diccionario de medicion
    t_mediciones.put_item(Item=medicion) #insertar DynamoDB

    # Ultimas mediciones del sector (mas recientes primero), filtradas por nodo
    resp = t_mediciones.query(
        KeyConditionExpression=Key("sector_id").eq(sector),
        ScanIndexForward=False,
        Limit=VENTANA,
    )
    del_nodo = [i for i in resp["Items"] if i["nodo_id"] == nodo]
    ultimas = del_nodo[:MEDICIONES_CONSECUTIVAS]

    if len(ultimas) < MEDICIONES_CONSECUTIVAS:
        return {"alerta": False, "motivo": "faltan mediciones"}
    if not all(es_anomala(i) for i in ultimas):
        return {"alerta": False, "motivo": "sin anomalia persistente"}
    if len(del_nodo) > MEDICIONES_CONSECUTIVAS and es_anomala(del_nodo[MEDICIONES_CONSECUTIVAS]):
        return {"alerta": False, "motivo": "alerta ya registrada"}

    detectado_ms = int(time.time() * 1000)
    alerta = {
        "sector_id": sector,
        "timestamp": detectado_ms,
        "nodo_id": nodo,
        "estado": "pendiente",
        "umbral_presion_bar": UMBRAL_PRESION,
        "mediciones": [
            {"timestamp": i["timestamp"], "presion_bar": i["presion_bar"]}
            for i in reversed(ultimas)
        ],
    }
    t_alertas.put_item(Item=alerta)
    return {"alerta": True, "nodo": nodo, "detectado_ms": detectado_ms}
