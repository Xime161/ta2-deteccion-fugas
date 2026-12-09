"""
Simulador de nodos de medicion (TA2 - deteccion de fugas en agua potable).

- 1 sector hidraulico, NUM_NODOS nodos.
- nodo01 es el nodo de entrada: mide presion y caudal. Los demas miden solo presion.
- Cada nodo publica cada 5 s en el topico fugas/<sector>/<nodo>.

Instalacion:  pip install paho-mqtt

Modos de uso:
1) Normal (sin fuga):
     python simulador_nodos.py
2) Una fuga puntual:
     python simulador_nodos.py --fuga nodo04 --inicio 30
3) Pruebas automaticas (para la verificacion del escenario de rendimiento):
     python simulador_nodos.py --pruebas 100 --calma 2
   Hace una fase de calma (sin fuga, con picos transitorios aislados) y luego N pruebas.
   En cada prueba se inyecta una fuga en un nodo distinto (en rondas aleatorias),
   se deja la fuga activa unos ciclos y se deja recuperar el sistema.
   Guarda los inicios de cada fuga en pruebas.csv y un resumen en resumen_simulacion.txt.
   Duracion aproximada: 35 s por prueba (100 pruebas = poco mas de 1 hora).
"""

import argparse
import csv
import json
import random
import ssl
import time

import paho.mqtt.client as mqtt

# ---------------- Configuracion ----------------
ENDPOINT = "a2fgsiwcxlu3cn-ats.iot.eu-central-1.amazonaws.com"
PUERTO = 8883
CERT = "certs/certificado.pem.crt"
CLAVE = "certs/clave_privada.pem.key"
CA = "certs/AmazonRootCA1.pem"

SECTOR = "sector01"
NUM_NODOS = 8              # entre 6 y 10 segun el escenario
PERIODO_S = 5              # segundos entre mediciones de un mismo nodo
ESPACIO_NODOS_S = 0.2      # separa publicaciones para que cada timestamp sea unico

# Valores simulados (hay que calibrarlos con datos reales)
PRESION_NORMAL = 3.5       # bar
CAIDA_PRESION_FUGA = 1.0   # bar menos en el nodo con fuga
CAIDA_PRESION_VECINOS = 0.3  # bar menos en los demas nodos
CAUDAL_NORMAL = 12.0       # L/s en la entrada
AUMENTO_CAUDAL_FUGA = 4.0  # L/s mas en la entrada

# Modo de pruebas automaticas
CICLOS_FUGA = 4            # ciclos (de 5 s) con la fuga activa en cada prueba
CICLOS_RECUPERACION = 3    # ciclos sin fuga entre pruebas
PROB_PICO = 0.03           # probabilidad de un pico transitorio aislado por medicion sin fuga
PRESION_PICO = 2.4         # bar durante un pico (una sola medicion)
# -----------------------------------------------


def crear_cliente():
    try:
        cliente = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="simulador_nodos_g9")
    except AttributeError:  # paho-mqtt 1.x
        cliente = mqtt.Client(client_id="simulador_nodos_g9")
    cliente.tls_set(ca_certs=CA, certfile=CERT, keyfile=CLAVE, tls_version=ssl.PROTOCOL_TLSv1_2)
    return cliente


def medicion(nodo_idx, nodo_id, fuga_activa, nodo_fuga, picos_on, contador):
    presion = random.gauss(PRESION_NORMAL, 0.05)
    caudal = random.gauss(CAUDAL_NORMAL, 0.3) if nodo_idx == 1 else None
    if fuga_activa:
        presion -= CAIDA_PRESION_FUGA if nodo_id == nodo_fuga else CAIDA_PRESION_VECINOS
        if caudal is not None:
            caudal += AUMENTO_CAUDAL_FUGA
    elif picos_on and random.random() < PROB_PICO:
        presion = random.gauss(PRESION_PICO, 0.05)  # pico transitorio de una sola medicion
        contador["picos"] += 1
    datos = {
        "sector_id": SECTOR,
        "nodo_id": nodo_id,
        "timestamp": int(time.time() * 1000),  # milisegundos (tipo Numero en DynamoDB)
        "presion_bar": round(presion, 3),
    }
    if caudal is not None:
        datos["caudal_ls"] = round(caudal, 3)
    return datos


def publicar_ciclo(cliente, nodo_fuga, fuga_activa, picos_on, contador, imprimir):
    """Publica una medicion de cada nodo. Devuelve {nodo_id: timestamp}."""
    marcas = {}
    inicio = time.time()
    for i in range(1, NUM_NODOS + 1):
        nodo_id = f"nodo{i:02d}"
        datos = medicion(i, nodo_id, fuga_activa, nodo_fuga, picos_on, contador)
        cliente.publish(f"fugas/{SECTOR}/{nodo_id}", json.dumps(datos), qos=1)
        marcas[nodo_id] = datos["timestamp"]
        if imprimir:
            print(f"fugas/{SECTOR}/{nodo_id}", datos)
        time.sleep(ESPACIO_NODOS_S)
    resto = PERIODO_S - (time.time() - inicio)
    if resto > 0:
        time.sleep(resto)
    return marcas


def modo_normal(cliente, fuga, inicio_fuga):
    t0 = time.time()
    contador = {"picos": 0}
    fuga_anunciada = False
    while True:
        fuga_activa = bool(fuga) and (time.time() - t0 >= inicio_fuga)
        if fuga_activa and not fuga_anunciada:
            print(f"*** FUGA INYECTADA en {fuga} - inicio (ms): {int(time.time() * 1000)}")
            fuga_anunciada = True
        publicar_ciclo(cliente, fuga, fuga_activa, False, contador, True)


def modo_pruebas(cliente, n_pruebas, calma_min, ruta_csv):
    contador = {"picos": 0}
    t0_ms = int(time.time() * 1000)
    realizadas = 0
    nodos = [f"nodo{i:02d}" for i in range(1, NUM_NODOS + 1)]

    # Secuencia de nodos: rondas aleatorias para que todos reciban fugas por igual
    secuencia = []
    while len(secuencia) < n_pruebas:
        ronda = nodos[:]
        random.shuffle(ronda)
        secuencia += ronda
    secuencia = secuencia[:n_pruebas]

    duracion_est = (calma_min * 60 + n_pruebas * (CICLOS_FUGA + CICLOS_RECUPERACION) * PERIODO_S) / 60
    print(f"Pruebas automaticas: {n_pruebas} fugas, calma inicial {calma_min} min. "
          f"Duracion estimada: {duracion_est:.0f} min. Ctrl+C para detener.")

    try:
        with open(ruta_csv, "w", newline="", encoding="utf-8") as f:
            escritor = csv.writer(f)
            escritor.writerow(["prueba", "nodo_id", "inicio_ms", "fin_ms"])

            # Fase de calma: sin fuga, con picos transitorios aislados
            ciclos_calma = int(calma_min * 60 / PERIODO_S)
            print(f"Fase de calma: {ciclos_calma} ciclos sin fuga...")
            for _ in range(ciclos_calma):
                publicar_ciclo(cliente, None, False, True, contador, False)

            for k, nodo in enumerate(secuencia, start=1):
                inicio_ms = fin_ms = None
                for c in range(CICLOS_FUGA):
                    marcas = publicar_ciclo(cliente, nodo, True, True, contador, False)
                    if c == 0:
                        inicio_ms = marcas[nodo]  # primera medicion anomala del nodo
                    fin_ms = marcas[nodo]
                escritor.writerow([k, nodo, inicio_ms, fin_ms])
                f.flush()
                realizadas = k
                print(f"Prueba {k}/{n_pruebas}: fuga en {nodo}, inicio (ms) {inicio_ms}")
                for _ in range(CICLOS_RECUPERACION):
                    publicar_ciclo(cliente, None, False, True, contador, False)
    except KeyboardInterrupt:
        print("Detenido por el usuario.")
    finally:
        fin_ms_total = int(time.time() * 1000)
        with open("resumen_simulacion.txt", "w", encoding="utf-8") as r:
            r.write(f"t0_ms={t0_ms}\n")
            r.write(f"fin_ms={fin_ms_total}\n")
            r.write(f"pruebas_solicitadas={n_pruebas}\n")
            r.write(f"pruebas_realizadas={realizadas}\n")
            r.write(f"picos_transitorios={contador['picos']}\n")
            r.write(f"nodos={NUM_NODOS}\n")
        print(f"Pruebas realizadas: {realizadas}. Picos transitorios inyectados: {contador['picos']}.")
        print(f"Archivos generados: {ruta_csv} y resumen_simulacion.txt")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fuga", help="nodo donde se inyecta una fuga puntual, por ejemplo nodo04")
    parser.add_argument("--inicio", type=int, default=30, help="segundos hasta iniciar la fuga puntual")
    parser.add_argument("--pruebas", type=int, default=0, help="numero de pruebas automaticas de fuga")
    parser.add_argument("--calma", type=float, default=2, help="minutos de calma inicial en modo pruebas")
    parser.add_argument("--salida", default="pruebas.csv", help="archivo CSV con los inicios de cada fuga")
    args = parser.parse_args()

    cliente = crear_cliente()
    cliente.connect(ENDPOINT, PUERTO, keepalive=30)
    cliente.loop_start()
    print(f"Conectado a {ENDPOINT}. {NUM_NODOS} nodos cada {PERIODO_S} s.")

    try:
        if args.pruebas > 0:
            modo_pruebas(cliente, args.pruebas, args.calma, args.salida)
        else:
            print("Ctrl+C para detener.")
            modo_normal(cliente, args.fuga, args.inicio)
    except KeyboardInterrupt:
        print("Detenido.")
    finally:
        cliente.loop_stop()
        cliente.disconnect()


if __name__ == "__main__":
    main()
