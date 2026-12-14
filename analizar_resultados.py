"""
Analiza las pruebas automaticas de deteccion de fugas (TA2).

Uso:
    python analizar_resultados.py pruebas.csv alertas.csv

- pruebas.csv: lo genera simulador_nodos.py (--pruebas N).
- alertas.csv: exportado de DynamoDB (tabla Alertas_g9, "Acciones" > "Descargar resultados a CSV").
- resumen_simulacion.txt (opcional, en la misma carpeta que pruebas.csv): lo genera el simulador.
- resultados_analisis.csv se guarda en la misma carpeta que pruebas.csv.

Criterios:
- Una alerta se asigna a la ultima prueba del mismo nodo que empezo antes que ella.
- Si pasan mas de 120 s desde el inicio de esa prueba, se considera alerta falsa.
- Las alertas anteriores al inicio de la corrida (t0_ms) se ignoran.
- Latencia = timestamp de la alerta (reloj de AWS) - inicio de la fuga (reloj de este equipo).
  Si el reloj del equipo esta desfasado, la latencia sale alterada: sincronizar la hora de Windows.
"""

import csv
import os
import statistics
import sys

LIMITE_S = 60          # meta del escenario de rendimiento
MAX_ASIGNACION_S = 120
TOLERANCIA_MS = 5000   # margen por desfase de relojes


def leer_pruebas(ruta):
    pruebas = []
    with open(ruta, newline="", encoding="utf-8-sig") as f:
        for fila in csv.DictReader(f):
            pruebas.append({
                "prueba": int(fila["prueba"]),
                "nodo": fila["nodo_id"],
                "inicio": int(fila["inicio_ms"]),
                "fin": int(fila["fin_ms"]),
            })
    return pruebas


def buscar_columna(columnas, nombre):
    for c in columnas:
        if c.strip().strip('"').lower().startswith(nombre):
            return c
    raise KeyError(f"No encuentro la columna '{nombre}' en el CSV de alertas. Columnas: {columnas}")


def leer_alertas(ruta):
    alertas = []
    with open(ruta, newline="", encoding="utf-8-sig") as f:
        lector = csv.DictReader(f)
        col_ts = buscar_columna(lector.fieldnames, "timestamp")
        col_nodo = buscar_columna(lector.fieldnames, "nodo_id")
        col_crit = next((c for c in lector.fieldnames if c.strip().strip('"').lower().startswith("criterio")), None)
        for fila in lector:
            criterio = fila[col_crit].strip() if col_crit and fila[col_crit] else "presion"
            alertas.append({
                "ts": int(float(fila[col_ts])),
                "nodo": fila[col_nodo].strip(),
                "criterio": criterio,
            })
    return sorted(alertas, key=lambda a: a["ts"])


def leer_resumen(ruta):
    datos = {}
    try:
        with open(ruta, encoding="utf-8") as f:
            for linea in f:
                if "=" in linea:
                    k, v = linea.strip().split("=", 1)
                    datos[k] = int(v)
    except FileNotFoundError:
        pass
    return datos


def main():
    if len(sys.argv) != 3:
        print("Uso: python analizar_resultados.py pruebas.csv alertas.csv")
        sys.exit(1)

    pruebas = leer_pruebas(sys.argv[1])
    alertas = leer_alertas(sys.argv[2])
    carpeta = os.path.dirname(os.path.abspath(sys.argv[1]))
    resumen = leer_resumen(os.path.join(carpeta, "resumen_simulacion.txt"))
    t0 = resumen.get("t0_ms", min(p["inicio"] for p in pruebas) - 120000)

    total_leidas = len(alertas)
    alertas = [a for a in alertas if a["ts"] >= t0]
    print(f"Alertas leidas: {total_leidas}. Dentro de esta corrida: {len(alertas)}.")

    asignadas = {p["prueba"]: [] for p in pruebas}   # alertas por presion, del nodo de la prueba
    caudal = {p["prueba"]: [] for p in pruebas}      # alertas por caudal de nodo01 durante la fuga
    falsas = []
    for a in alertas:
        if a["criterio"] == "caudal":
            candidatas = [p for p in pruebas if p["inicio"] <= a["ts"] + TOLERANCIA_MS]
            if candidatas:
                p = max(candidatas, key=lambda x: x["inicio"])
                if a["ts"] - p["inicio"] <= MAX_ASIGNACION_S * 1000:
                    caudal[p["prueba"]].append(a)
                    continue
            falsas.append(a)
            continue
        candidatas = [p for p in pruebas if p["nodo"] == a["nodo"] and p["inicio"] <= a["ts"] + TOLERANCIA_MS]
        if not candidatas:
            falsas.append(a)
            continue
        p = max(candidatas, key=lambda x: x["inicio"])
        if a["ts"] - p["inicio"] > MAX_ASIGNACION_S * 1000:
            falsas.append(a)
        else:
            asignadas[p["prueba"]].append(a)

    latencias = []
    detectadas = 0
    dentro_limite = 0
    duplicadas = 0
    alertas_caudal = 0
    filas = []
    for p in pruebas:
        por_presion = asignadas[p["prueba"]]
        por_caudal = caudal[p["prueba"]]
        todas = sorted(por_presion + por_caudal, key=lambda a: a["ts"])
        if not todas:
            filas.append([p["prueba"], p["nodo"], p["inicio"], "", "", "", "SIN ALERTA"])
            continue
        detectadas += 1
        primera = todas[0]
        lat = (primera["ts"] - p["inicio"]) / 1000
        latencias.append(lat)
        if lat <= LIMITE_S:
            dentro_limite += 1
        estado = "OK"
        if len(por_presion) > 1:
            duplicadas += len(por_presion) - 1
            estado = f"OK con {len(por_presion) - 1} duplicada(s)"
        if por_caudal:
            alertas_caudal += len(por_caudal)
            estado += f" + {len(por_caudal)} por caudal"
        filas.append([p["prueba"], p["nodo"], p["inicio"], primera["ts"], f"{lat:.2f}", primera["criterio"], estado])

    n = len(pruebas)
    print("")
    print("RESULTADOS")
    print(f"Pruebas con fuga: {n}")
    print(f"Fugas detectadas: {detectadas} de {n}")
    print(f"Alertas dentro de {LIMITE_S} s: {dentro_limite} de {n} ({100 * dentro_limite / n:.1f} %)")
    if latencias:
        print(f"Latencia (s): minima {min(latencias):.2f}, mediana {statistics.median(latencias):.2f}, "
              f"promedio {statistics.mean(latencias):.2f}, maxima {max(latencias):.2f}")
        if min(latencias) < 0:
            print("AVISO: hay latencias negativas. El reloj del equipo esta adelantado respecto a AWS.")
            print("       Sincroniza la hora de Windows y repite la corrida.")
    print(f"Alertas duplicadas: {duplicadas}")
    print(f"Alertas por caudal (nodo01 durante la fuga): {alertas_caudal}")
    print(f"Alertas falsas (no asociadas a una fuga inyectada): {len(falsas)}")
    if "picos_transitorios" in resumen:
        print(f"Picos transitorios aislados inyectados: {resumen['picos_transitorios']}")

    # Cota inferior (95 % de confianza) de la tasa de exito si no hubo fallos
    if dentro_limite == n and n > 0:
        cota = 0.05 ** (1 / n)
        print(f"Con {n} de {n} aciertos, la tasa real de exito es al menos {100 * cota:.1f} % (confianza 95 %).")

    salida = os.path.join(carpeta, "resultados_analisis.csv")
    with open(salida, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["prueba", "nodo_id", "inicio_ms", "alerta_ms", "latencia_s", "criterio", "estado"])
        w.writerows(filas)
    print(f"Detalle por prueba guardado en {salida}")


if __name__ == "__main__":
    main()
