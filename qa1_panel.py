"""QA-1 G9: prueba del panel EXISTENTE. No cambia AWS ni el simulador original."""
import argparse, csv, json, re, statistics, subprocess, sys, time
from pathlib import Path
from datetime import datetime


def ms(): return int(time.time()*1000)


def simulate(n, out):
    import simulador_nodos as sim
    import random
    p = Path(out)
    original = sim.medicion
    samples = []
    def record(*a, **kw):
        d = original(*a, **kw)
        samples.append(d)
        return d
    sim.medicion = record
    client = sim.crear_cliente()
    client.connect(sim.ENDPOINT, sim.PUERTO, keepalive=30)
    client.loop_start()
    counter = {'picos': 0}
    seq = []
    while len(seq)<n:
        nodes = [f'nodo{i:02d}' for i in range(1, sim.NUM_NODOS+1)]
        random.shuffle(nodes); seq.extend(nodes)
    try:
        print('Calma inicial: 2 minutos.', flush=True)
        for _ in range(int(120/sim.PERIODO_S)):
            sim.publicar_ciclo(client,None,False,True,counter,False); samples.clear()
        with (p/'eventos.jsonl').open('w',encoding='utf-8') as f:
            for i,node in enumerate(seq[:n],1):
                samples.clear()
                for _ in range(sim.CICLOS_FUGA):
                    sim.publicar_ciclo(client,node,True,True,counter,False)
                # t0 del sector: primera muestra realmente anómala durante la fuga.
                relevant = [s for s in samples if (s['nodo_id']==node and s['presion_bar']<3.0) or (s['nodo_id']=='nodo01' and s.get('caudal_ls',0)>14.0)]
                event = dict(prueba=i,nodo=node,inicio_ms=min((s['timestamp'] for s in relevant), default=None), muestras=list(samples))
                f.write(json.dumps(event)+'\n'); f.flush()
                print(f'Fuga {i}/{n} en {node}',flush=True)
                for _ in range(sim.CICLOS_RECUPERACION):
                    sim.publicar_ciclo(client,None,False,True,counter,False); samples.clear()
    finally:
        client.loop_stop(); client.disconnect()


DOM = r'''() => {
  if(document.visibilityState !== 'visible' || document.querySelector('#vistaPanel').classList.contains('hidden')) return [];
  return Array.from(document.querySelectorAll('#tbodyAlertas tr[data-qa1-ts]')).filter(e => {
    const r=e.getBoundingClientRect(), s=getComputedStyle(e);
    return r.width>0 && r.height>0 && r.bottom>0 && r.top<innerHeight && r.right>0 && r.left<innerWidth && s.visibility==='visible' && s.display!=='none';
  }).map(e=>({timestamp:Number(e.dataset.qa1Ts),nodo_id:e.dataset.qa1Nodo,sector_id:e.dataset.qa1Sector,visto_ms:Date.now(),texto:e.innerText}));
}'''

def analyze(out,n, seen, alerts):
    out=Path(out)
    events=[json.loads(l) for l in (out/'eventos.jsonl').read_text(encoding='utf-8').splitlines()] if (out/'eventos.jsonl').exists() else []
    rows=[]
    for e in events:
        t0=e['inicio_ms']; node=e['nodo']; matches=[]
        data={s['timestamp']:s for s in e['muestras']}
        for key,a in alerts.items():
            if key not in seen or t0 is None: continue
            readings=a.get('mediciones') or []
            if not readings: continue
            try: sample=data.get(max(int(r['timestamp']) for r in readings))
            except (KeyError,ValueError,TypeError): continue
            if not sample or sample['nodo_id']!=a['nodo_id']: continue
            criterion=a.get('criterio','presion')
            pressure=(criterion in ('presion','ambos') and a['nodo_id']==node and sample['presion_bar']<3.0)
            flow=(criterion in ('caudal','ambos') and a['nodo_id']=='nodo01' and sample.get('caudal_ls',0)>14.0)
            if not (pressure or flow): continue
            t=seen[key]['visto_ms']
            if t>=t0: matches.append((t,a))
        if matches:
            t,a=min(matches,key=lambda x:x[0]); latency=(t-t0)/1000
            rows.append([e['prueba'],node,t0,a['nodo_id'],a.get('criterio'),a['timestamp'],t,round(latency,3),'CUMPLE' if latency<=60 else 'FUERA DE LIMITE'])
        else: rows.append([e['prueba'],node,t0,'','','','','','SIN VISUALIZACION VERIFICADA'])
    with (out/'qa1_resultados.csv').open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f);w.writerow(['prueba','nodo_fuga','inicio_ms','nodo_alerta','criterio','alerta_aws_ms','visible_ms','latencia_s','estado']);w.writerows(rows)
    lat=[r[7] for r in rows if isinstance(r[7],(int,float))]; ok=sum(r[-1]=='CUMPLE' for r in rows)
    status='CUMPLE ESCENARIO (100 eventos)' if n==100 and len(rows)==100 and ok>=95 else ('NO CUMPLE / EVIDENCIA INSUFICIENTE' if n==100 else 'LOTE PARCIAL: NO VALIDA POR SI SOLO 100 EVENTOS')
    lines=[f'Eventos ejecutados: {len(rows)} de {n}',f'Visualizaciones verificadas: {len(lat)}',f'En <=60 s: {ok}/{n}',status]
    if lat: lines += [f'Min: {min(lat):.3f} s | Mediana: {statistics.median(lat):.3f} s | Max: {max(lat):.3f} s | Promedio: {statistics.mean(lat):.3f} s']
    (out/'qa1_resumen.txt').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print('\n'+'\n'.join(lines));print('Archivos:',out)


def run(n):
    from playwright.sync_api import sync_playwright
    here=Path(__file__).resolve().parent
    if not (here/'simulador_nodos.py').exists() or not (here/'certs').is_dir():
        sys.exit('Extrae los archivos junto a simulador_nodos.py y certs/.')
    panel=here/'panel_g9_qa1.html'
    if not panel.exists(): sys.exit('Falta panel_g9_qa1.html.')
    out=here/('qa1_'+datetime.now().strftime('%Y%m%d_%H%M%S'));out.mkdir()
    alerts={};seen={};proc=None; api_errors=[]
    def receive(response):
        if response.request.method!='GET' or not re.search(r'/alertas(?:[/?]|$)',response.url): return
        if response.status!=200:
            api_errors.append(dict(timestamp=ms(),status=response.status));return
        try:
            payload=response.json()
            if isinstance(payload,dict): payload=payload.get('alertas',payload.get('items',payload.get('Items',payload.get('body',[]))))
            if isinstance(payload,str): payload=json.loads(payload)
            if not isinstance(payload,list): return
            for a in payload:
                if not isinstance(a,dict) or 'timestamp' not in a or 'nodo_id' not in a: continue
                a['timestamp']=int(a['timestamp']); alerts[(a['timestamp'],a['nodo_id'])]=a
        except Exception as exc: api_errors.append(dict(timestamp=ms(),error=str(exc)))
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=False,args=['--start-maximized'])
        ctx=browser.new_context(no_viewport=True)
        ctx.on('response',receive)
        page=ctx.new_page();page.goto(panel.as_uri())
        print('Inicia sesion como operador1 en el PANEL abierto. No uses modo demo.',flush=True)
        print('Activa fecha y hora automaticas de Windows. Cierra otros simuladores. Mantén el navegador visible, sin minimizar.',flush=True)
        try:
            page.wait_for_function("""() => !DEMO && sesion && !sesion.esAdmin && sesion.usuario === 'operador1' && document.querySelector('#estadoAlertas').textContent.startsWith('Actualizado') && document.querySelector('#p_umbral_presion_bar') && document.querySelector('#p_umbral_caudal_ls') && Number(document.querySelector('#p_umbral_presion_bar').value)===3 && Number(document.querySelector('#p_umbral_caudal_ls').value)===14""",timeout=300000)
            print('Panel conectado y umbrales 3 bar / 14 L/s confirmados. Inicia prueba automaticamente.',flush=True)
            page.bring_to_front()
            start=ms()
            proc=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'--simular','--pruebas',str(n),'--out',str(out)],cwd=here)
            end=None
            while True:
                if page.is_closed(): raise RuntimeError('Se cerro el panel.')
                page.wait_for_timeout(200)
                for item in page.evaluate(DOM):
                    key=(item['timestamp'],item['nodo_id'])
                    if item['timestamp']<start or key in seen or item['sector_id']!='sector01': continue
                    seen[key]=item
                    with (out/'visualizaciones.jsonl').open('a',encoding='utf-8') as f:f.write(json.dumps(item,ensure_ascii=False)+'\n')
                    print('Vista:',item['nodo_id'],item['timestamp'],flush=True)
                if api_errors and api_errors[-1].get('status')==401: raise RuntimeError('Sesion expirada o no autorizada. Lote interrumpido; vuelve a iniciar un lote nuevo.')
                if proc.poll() is not None:
                    if end is None:end=time.monotonic()+65
                    if time.monotonic()>=end:break
            if proc.returncode: print('AVISO: simulador termino con error.',proc.returncode)
        except KeyboardInterrupt: print('Prueba interrumpida.')
        except Exception as exc: print('AVISO:',exc)
        finally:
            if proc is not None:
                if proc.poll() is None:proc.terminate();proc.wait()
                (out/'alertas_api.json').write_text(json.dumps(list(alerts.values()),ensure_ascii=False),encoding='utf-8')
                (out/'errores_api.json').write_text(json.dumps(api_errors,ensure_ascii=False),encoding='utf-8')
                analyze(out,n,seen,alerts)
            browser.close()

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--pruebas',type=int,choices=[10,50,100],default=10);p.add_argument('--simular',action='store_true');p.add_argument('--out');a=p.parse_args()
    if a.simular:simulate(a.pruebas,a.out)
    else:run(a.pruebas)
