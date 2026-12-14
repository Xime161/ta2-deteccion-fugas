#!/usr/bin/env python3
"""
QA-3 - Iteracion 2 (seguridad) - Grupo 9
Un usuario del grupo 'operador' intenta 100 veces cambiar el umbral.
Esperado: 100 respuestas 403, el umbral no cambia y quedan 100 registros en Auditoria_g9.

Uso:
    python3 qa3.py                 # pide usuario y contrasena por teclado
    python3 qa3.py --intentos 100 --valor 9.9

Solo usa la biblioteca estandar. Si tienes boto3 y credenciales de AWS configuradas,
ademas cuenta automaticamente los registros nuevos en Auditoria_g9.
No guarda contrasenas ni tokens en disco.
"""
import argparse
import getpass
import json
import sys
import time
import urllib.error
import urllib.request

REGION = "eu-central-1"
CLIENT_ID = "<id-del-cliente-de-aplicacion>"  # cliente de aplicacion de Cognito (sin secreto)
API_URL = "https://<id-api>.execute-api.eu-central-1.amazonaws.com/prod/umbral"
TABLA_AUDITORIA = "Auditoria_g9"


def llamar(url, metodo="GET", cuerpo=None, cabeceras=None):
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    req = urllib.request.Request(url, data=datos, method=metodo, headers=cabeceras or {})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def iniciar_sesion(usuario, contrasena):
    """InitiateAuth (USER_PASSWORD_AUTH) contra Cognito. Devuelve el ID token."""
    status, texto = llamar(
        f"https://cognito-idp.{REGION}.amazonaws.com/",
        "POST",
        {
            "AuthFlow": "USER_PASSWORD_AUTH",
            "ClientId": CLIENT_ID,
            "AuthParameters": {"USERNAME": usuario, "PASSWORD": contrasena},
        },
        {
            "Content-Type": "application/x-amz-json-1.1",
            "X-Amz-Target": "AWSCognitoIdentityProviderService.InitiateAuth",
        },
    )
    if status != 200:
        sys.exit(f"No se pudo iniciar sesion ({status}): {texto}")
    res = json.loads(texto)
    if "AuthenticationResult" not in res:
        sys.exit(f"Cognito pidio un paso adicional ({res.get('ChallengeName')}); revisa el usuario.")
    return res["AuthenticationResult"]["IdToken"]


def leer_umbral(token):
    status, texto = llamar(API_URL, "GET", cabeceras={"Authorization": token})
    if status != 200:
        sys.exit(f"No se pudo leer el umbral ({status}): {texto}")
    datos = json.loads(texto)
    # La API devuelve umbral_presion_bar; "umbral" era el nombre de la primera version
    return datos.get("umbral_presion_bar", datos.get("umbral"))


def contar_auditoria(usuario, desde_ms):
    try:
        import boto3
        from boto3.dynamodb.conditions import Key
    except ImportError:
        return None
    try:
        tabla = boto3.resource("dynamodb", region_name=REGION).Table(TABLA_AUDITORIA)
        total, kwargs = 0, {
            "KeyConditionExpression": Key("usuario").eq(usuario) & Key("timestamp").gte(desde_ms),
            "Select": "COUNT",
            "ConsistentRead": True,
        }
        while True:
            r = tabla.query(**kwargs)
            total += r["Count"]
            if "LastEvaluatedKey" not in r:
                return total
            kwargs["ExclusiveStartKey"] = r["LastEvaluatedKey"]
    except Exception as e:  # sin credenciales o sin permiso
        print(f"(No se pudo consultar DynamoDB automaticamente: {e})")
        return None


def main():
    p = argparse.ArgumentParser(description="Prueba QA-3: 100 intentos de un operador")
    p.add_argument("--usuario", help="usuario del grupo operador")
    p.add_argument("--intentos", type=int, default=100)
    p.add_argument("--valor", type=float, default=9.9, help="umbral que el operador intenta poner")
    a = p.parse_args()

    usuario = a.usuario or input("Usuario operador: ").strip()
    token = iniciar_sesion(usuario, getpass.getpass("Contrasena: "))

    # 0) Sin token -> 401 (lo responde API Gateway, la Lambda no se ejecuta)
    s401, _ = llamar(API_URL, "PUT", {"umbral": a.valor}, {"Content-Type": "application/json"})
    print(f"Sin token: HTTP {s401} {'OK' if s401 == 401 else 'INESPERADO'}")

    umbral_antes = leer_umbral(token)
    inicio_ms = int(time.time() * 1000)
    print(f"Umbral antes: {umbral_antes}  |  inicio: {inicio_ms} ms")

    codigos = {}
    for i in range(1, a.intentos + 1):
        s, _ = llamar(API_URL, "PUT", {"umbral": a.valor},
                      {"Content-Type": "application/json", "Authorization": token})
        codigos[s] = codigos.get(s, 0) + 1
        if i % 10 == 0:
            print(f"  {i}/{a.intentos} intentos -> {codigos}")

    time.sleep(1)
    umbral_despues = leer_umbral(token)
    auditados = contar_auditoria(usuario, inicio_ms)

    ok_403 = codigos.get(403, 0) == a.intentos
    ok_umbral = umbral_antes == umbral_despues
    print("\n===== RESULTADO QA-3 =====")
    print(f"Respuestas: {codigos}  -> {a.intentos} x 403: {'CUMPLE' if ok_403 else 'NO CUMPLE'}")
    print(f"Umbral: antes {umbral_antes}, despues {umbral_despues} -> {'CUMPLE' if ok_umbral else 'NO CUMPLE'}")
    if auditados is None:
        print("Auditoria: verifica en la consola de DynamoDB > Auditoria_g9 > Consulta:")
        print(f"   usuario = {usuario}   y   timestamp >= {inicio_ms}   -> deben salir {a.intentos} elementos")
    else:
        ok_aud = auditados == a.intentos
        print(f"Auditoria: {auditados} registros nuevos -> {'CUMPLE' if ok_aud else 'NO CUMPLE'}")
    sys.exit(0 if (ok_403 and ok_umbral) else 1)


if __name__ == "__main__":
    main()
