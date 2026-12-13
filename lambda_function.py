"""
Lambda de deteccion de fugas (TA2).

La regla de IoT Core envia cada medicion a esta funcion. La funcion:
1. Guarda la medicion en Mediciones_g9.
2. Revisa las ultimas 3 mediciones del mismo nodo.
3. Si las 3 estan por debajo del umbral de presion (anomalia persistente),
   registra una alerta de posible fuga en Alertas_g9.
No repite la alerta mientras el nodo siga en anomalia.
"""

import os
import time
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key

dynamodb = boto3.resource("dynamodb")
t_mediciones = dynamodb.Table(os.environ.get("TABLA_MEDICIONES", "Mediciones_g9"))
t_alertas = dynamodb.Table(os.environ.get("TABLA_ALERTAS", "Alertas_g9"))

UMBRAL_PRESION = Decimal(os.environ.get("UMBRAL_PRESION", "3.0"))  # bar
UMBRAL_CAUDAL = Decimal(os.environ.get("UMBRAL_CAUDAL", "14.0"))   # L/s
MEDICIONES_CONSECUTIVAS = 3
VENTANA = 40


def es_anomala(item):
    return item["presion_bar"] < UMBRAL_PRESION


def es_anomala_caudal(item):
    return item["caudal_ls"] > UMBRAL_CAUDAL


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
    if "caudal_ls" in event:
        medicion["caudal_ls"] = Decimal(str(event["caudal_ls"]))
    t_mediciones.put_item(Item=medicion)

    resp = t_mediciones.query(
        KeyConditionExpression=Key("sector_id").eq(sector),
        ScanIndexForward=False,
        Limit=VENTANA,
    )
    del_nodo = [i for i in resp["Items"] if i["nodo_id"] == nodo]
    ultimas = del_nodo[:MEDICIONES_CONSECUTIVAS]

    if len(ultimas) < MEDICIONES_CONSECUTIVAS:
        return {"alerta": False, "motivo": "faltan mediciones"}

    tiene_caudal = "caudal_ls" in ultimas[0]
    presion_persistente = all(es_anomala(i) for i in ultimas)
    caudal_persistente = tiene_caudal and all(es_anomala_caudal(i) for i in ultimas)

    if not (presion_persistente or caudal_persistente):
        return {"alerta": False, "motivo": "sin anomalia persistente"}

    anterior = del_nodo[MEDICIONES_CONSECUTIVAS] if len(del_nodo) > MEDICIONES_CONSECUTIVAS else None
    if anterior is not None:
        if (presion_persistente and es_anomala(anterior)) or (caudal_persistente and es_anomala_caudal(anterior)):
            return {"alerta": False, "motivo": "alerta ya registrada"}

    detectado_ms = int(time.time() * 1000)
    if presion_persistente and caudal_persistente:
        criterio = "ambos"
    elif presion_persistente:
        criterio = "presion"
    else:
        criterio = "caudal"

    alerta = {
        "sector_id": sector,
        "timestamp": detectado_ms,
        "nodo_id": nodo,
        "estado": "pendiente",
        "criterio": criterio,
        "umbral_presion_bar": UMBRAL_PRESION,
        "umbral_caudal_ls": UMBRAL_CAUDAL,
        "mediciones": [
            {"timestamp": i["timestamp"], "presion_bar": i["presion_bar"]}
            for i in reversed(ultimas)
        ],
    }
    t_alertas.put_item(Item=alerta)
    return {"alerta": True, "nodo": nodo, "criterio": criterio, "detectado_ms": detectado_ms}
