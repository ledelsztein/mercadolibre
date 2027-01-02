"""
Genera dashboard_data.json (a partir de pnl_data.json + base_ventas.json +
base_envios.json + cat_names.json) y arma dashboard_output.html listo para
publicar como Artifact.

base_ventas.json (generado por compute_base_ventas.py) tiene un registro por
orden con venta/costo/cargo ya resueltos (siempre neto, sin desglose de
descuentos -- ver mercadolibre-base-ventas). base_envios.json tiene el
ingreso/costo real de envio por orden (ya prorrateado si el shipment es
compartido) -- se cruzan por order_id para sacar el envio neto de cada venta.
De ahi se calculan "Rentabilidad por producto", "Por Categoria" y "Envios
por tipo" de forma consistente (mismo Resultado Neto en los tres).

Los PERIODOS (mismos rangos de fecha que build_pnl_data.py) definen que
ordenes caen en Mayo/Junio/Julio/Hoy -- mantener sincronizados los dos
scripts si cambian los cortes de mes.

Uso:
    python build_dashboard_data.py
"""
import json
import os
from datetime import date
from cat_names import load_cat_names

PNL = json.load(open('pnl_data.json', encoding='utf-8'))
CAT_NAMES = load_cat_names(r.get('cat_id') for r in json.load(open('base_ventas.json', encoding='utf-8')).values())

# (periodo corto para dashboard_data.json, fecha_desde, fecha_hasta) -- el
# periodo corto debe ser la primera palabra en minuscula del label de PNL
PERIODOS = [
    ('mayo', '2026-05-01', '2026-05-31'),
    ('junio', '2026-06-01', '2026-06-30'),
    ('julio', '2026-07-01', '2026-07-31'),
    ('agosto', '2026-08-01', '2026-08-31'),
    ('septiembre', '2026-09-01', '2026-09-30'),
    ('octubre', '2026-10-01', '2026-10-31'),
    ('noviembre', '2026-11-01', '2026-11-30'),
    ('diciembre', '2026-12-01', '2026-12-31'),
    ('enero', '2027-01-01', '2027-01-01'),
]
# El dashboard muestra solo los ultimos 3 meses cerrados + el mes en curso
# (pedido de Lucas, 2026-09-25, para que no quede tan largo). El Sheet sigue
# teniendo todos los meses. El listado de ordenes y las ventas moviles no se
# recortan (ya son por fecha, no por columna de mes).
PERIODOS = PERIODOS[-4:]

mes_key_by_label = {label.lower().split(' ')[0]: label for label in PNL}

for label, m in PNL.items():
    m['label'] = label
    m['parcial'] = '(parcial' in label.lower()
    m['total_ingresos'] = m['ventas'] + m['envios_ingreso']
    m['total_egresos'] = (m['cogs'] + m['cargo_venta'] + m['cargo_cupon'] + m['egreso_envio'] + m['publicidad']
                            + m['logistica_flex'] + m['otros_log'] + m['otros_cargos'] + m['gastos_agencia']
                            + m['cargo_colecta_full'] + m['cargo_almacenamiento_full'] + m['adelanto']
                            + m['mi_pagina'] + m['devoluciones'])
    m['resultado_bruto'] = m['total_ingresos'] - m['total_egresos']
    m['margen_bruto'] = m['resultado_bruto'] / m['ventas'] if m['ventas'] else 0
    m['total_impuestos'] = m['autonomos'] + (m['percepciones'] or 0) + m['iibb']
    m['resultado_neto'] = m['resultado_bruto'] - m['total_impuestos'] if m['percepciones'] is not None else None
    m['margen_neto'] = (m['resultado_neto'] / m['ventas']) if (m['resultado_neto'] is not None and m['ventas']) else None

    # Version estimada (pedido de Lucas, 2026-09-17) para el mes en curso: si
    # falta el dato real de Percepciones y/o IIBB, se usa el estimado que ya
    # trae pnl_data.json (ultimo valor real conocido) para poder mostrar un
    # Resultado Neto aproximado en vez de dejarlo "pendiente" todo el mes.
    if m['percepciones'] is None or m['iibb'] == 0:
        percepciones_est = m['percepciones'] if m['percepciones'] is not None else m.get('percepciones_estimado')
        iibb_est = m['iibb'] if m['iibb'] else m.get('iibb_estimado')
        if percepciones_est is not None and iibb_est is not None:
            m['total_impuestos_estimado'] = m['autonomos'] + percepciones_est + iibb_est
            m['resultado_neto_estimado'] = m['resultado_bruto'] - m['total_impuestos_estimado']
            m['margen_neto_estimado'] = (m['resultado_neto_estimado'] / m['ventas']) if m['ventas'] else None

    # Punto de equilibrio: clasificacion fijo/variable pedida por Lucas
    # (impuestos -- IIBB y percepciones -- quedan afuera del calculo).
    # cargo_colecta_full/cargo_almacenamiento_full/adelanto (2026-07-31)
    # tambien son Costo Variable, per Lucas. Devoluciones = Variable y
    # Mi pagina = Fijo (2026-09-25); 'publicidad' es el total de Publicidad
    # Ventas + Publicidad Pagina, las dos fijas.
    m['costos_variables'] = (m['cogs'] + m['cargo_venta'] + m['cargo_cupon'] + m['egreso_envio'] + m['logistica_flex'] + m['otros_log']
                              + m['cargo_colecta_full'] + m['cargo_almacenamiento_full'] + m['adelanto'] + m['devoluciones'])
    m['costos_fijos'] = m['publicidad'] + m['mi_pagina'] + m['otros_cargos'] + m['gastos_agencia'] + m['autonomos']
    m['margen_contribucion'] = m['total_ingresos'] - m['costos_variables']
    m['margen_contribucion_pct'] = m['margen_contribucion'] / m['ventas'] if m['ventas'] else 0
    m['punto_equilibrio'] = (m['costos_fijos'] / m['margen_contribucion_pct']) if m['margen_contribucion_pct'] > 0 else None
    m['pct_punto_equilibrio'] = (m['ventas'] / m['punto_equilibrio']) if m['punto_equilibrio'] else None

base_ventas_all = list(json.load(open('base_ventas.json', encoding='utf-8')).values())
base_envios_all = list(json.load(open('base_envios.json', encoding='utf-8')).values())
envio_neto_by_order = {r['order_id']: r['costo_c'] - r['ingreso_c'] for r in base_envios_all}

pnl_out = {}
for periodo, _, _ in PERIODOS:
    if periodo in mes_key_by_label:
        pnl_out[periodo] = PNL[mes_key_by_label[periodo]]

productos = {}
categorias = {}
envios_tipo = {}
for periodo, desde, hasta in PERIODOS:
    registros = [r for r in base_ventas_all if desde <= r['fecha'] <= hasta]
    if not registros:
        continue

    by_item = {}
    by_tipo = {}
    for r in registros:
        venta = r['importe_c']
        costo = -r['costo_c']
        cargo = -(r['cargo_var_c'] + r['cargo_fij_c'] + r.get('cargo_cupon_c', 0.0))
        envio = envio_neto_by_order.get(r['order_id'], 0.0)

        item = by_item.setdefault(r['item_id'], {
            'sku': r['sku'], 'title': r['title'], 'cat_id': r.get('cat_id'), 'qty': 0,
            'venta': 0.0, 'costo': 0.0, 'cargo': 0.0, 'envio': 0.0,
        })
        item['qty'] += r['qty']
        item['venta'] += venta
        item['costo'] += costo
        item['cargo'] += cargo
        item['envio'] += envio

        t = by_tipo.setdefault(r['tipo_envio'], {'shipments': 0, 'venta': 0.0, 'costo': 0.0, 'cargo': 0.0, 'envio': 0.0})
        t['shipments'] += 1
        t['venta'] += venta
        t['costo'] += costo
        t['cargo'] += cargo
        t['envio'] += envio

    plist = []
    for item_id, d in by_item.items():
        resultado_neto = d['venta'] - d['cargo'] - d['envio'] - d['costo']
        margen_pct = resultado_neto / d['venta'] if d['venta'] else 0
        plist.append({
            'sku': d['sku'], 'item_id': item_id, 'title': d['title'], 'cat': CAT_NAMES.get(d['cat_id'], d['cat_id']),
            'qty': d['qty'], 'ventas': round(d['venta'], 2), 'costo': round(d['costo'], 2),
            'cargo': round(d['cargo'], 2), 'descuento': 0.0, 'envio': round(d['envio'], 2),
            'margen': round(resultado_neto, 2), 'margen_pct': round(margen_pct, 4),
        })
    plist.sort(key=lambda x: -x['margen'])
    productos[periodo] = plist

    by_cat = {}
    for p in plist:
        c = by_cat.setdefault(p['cat'], {'qty': 0, 'venta': 0.0, 'costo': 0.0, 'margen': 0.0})
        c['qty'] += p['qty']
        c['venta'] += p['ventas']
        c['costo'] += p['costo']
        c['margen'] += p['margen']
    clist = []
    for cat_name, c in by_cat.items():
        margen_pct = c['margen'] / c['venta'] if c['venta'] else 0
        clist.append({
            'cat': cat_name, 'qty': c['qty'], 'ventas': round(c['venta'], 2), 'costo': round(c['costo'], 2),
            'margen': round(c['margen'], 2), 'margen_pct': round(margen_pct, 4),
        })
    clist.sort(key=lambda x: -x['ventas'])
    categorias[periodo] = clist

    tlist = []
    for tipo, t in sorted(by_tipo.items(), key=lambda x: -x[1]['venta']):
        egreso_total = t['cargo'] + t['costo'] + t['envio']
        tlist.append({
            'tipo': tipo, 'tipo_key': tipo,
            'shipments': t['shipments'], 'ingreso': round(t['venta'], 2),
            'egreso': round(egreso_total, 2),
        })
    envios_tipo[periodo] = tlist

# ---------- vistas pivotadas (todos los meses en columnas, sin repetir filas -- mismo criterio que el Sheet) ----------
periodos_presentes = [p for p, _, _ in PERIODOS if p in productos]
meses_pivot = [{'key': p, 'label': pnl_out[p]['label']} for p in periodos_presentes if p in pnl_out]

categorias_pivot = {}
productos_pivot = {}
for p in periodos_presentes:
    for c in categorias[p]:
        cp = categorias_pivot.setdefault(c['cat'], {'cat': c['cat'], 'meses': {}})
        cp['meses'][p] = {'venta': c['ventas'], 'costo': c['costo'], 'margen': c['margen']}
    for pr in productos[p]:
        pp = productos_pivot.setdefault(pr['item_id'], {'item_id': pr['item_id'], 'sku': pr['sku'], 'title': pr['title'], 'cat': pr['cat'], 'meses': {}})
        pp['meses'][p] = {'venta': pr['ventas'], 'costo': pr['costo'], 'margen': pr['margen']}

for cp in categorias_pivot.values():
    cp['total'] = {
        'venta': round(sum(v['venta'] for v in cp['meses'].values()), 2),
        'costo': round(sum(v['costo'] for v in cp['meses'].values()), 2),
        'margen': round(sum(v['margen'] for v in cp['meses'].values()), 2),
    }
for pp in productos_pivot.values():
    pp['total'] = {
        'venta': round(sum(v['venta'] for v in pp['meses'].values()), 2),
        'costo': round(sum(v['costo'] for v in pp['meses'].values()), 2),
        'margen': round(sum(v['margen'] for v in pp['meses'].values()), 2),
    }

categorias_pivot_list = sorted(categorias_pivot.values(), key=lambda c: -c['total']['margen'])
productos_pivot_list = sorted(productos_pivot.values(), key=lambda p: -p['total']['margen'])

venta_total_mes = {p: sum(t['ingreso'] for t in envios_tipo[p]) for p in periodos_presentes}
envios_pivot = {}
for p in periodos_presentes:
    for t in envios_tipo[p]:
        ep = envios_pivot.setdefault(t['tipo'], {'tipo': t['tipo'], 'meses': {}})
        ep['meses'][p] = t['ingreso']
tot_venta_todos_meses = sum(venta_total_mes.values())
for ep in envios_pivot.values():
    ep['total'] = round(sum(ep['meses'].values()), 2)
    ep['total_pct'] = round(ep['total'] / tot_venta_todos_meses, 4) if tot_venta_todos_meses else 0
    ep['meses_pct'] = {p: round(v / venta_total_mes[p], 4) if venta_total_mes.get(p) else 0 for p, v in ep['meses'].items()}
envios_pivot_list = sorted(envios_pivot.values(), key=lambda e: -e['total'])

# ---------- listado de ordenes individuales (para el filtro Fecha/Order_ID del dashboard) ----------
ordenes = []
for r in base_ventas_all:
    venta = r['importe_c']
    costo = -r['costo_c']
    cargo = -(r['cargo_var_c'] + r['cargo_fij_c'] + r.get('cargo_cupon_c', 0.0))
    envio = envio_neto_by_order.get(r['order_id'], 0.0)
    resultado_neto = venta - cargo - envio - costo
    ordenes.append({
        'order_id': str(r['order_id']), 'pack_id': str(r['pack_id']) if r.get('pack_id') else '',
        'fecha': r['fecha'], 'item_id': r['item_id'], 'sku': r['sku'], 'title': r['title'],
        'cat': CAT_NAMES.get(r.get('cat_id'), r.get('cat_id')), 'tipo_envio': r['tipo_envio'], 'qty': r['qty'],
        'venta': round(venta, 2), 'costo': round(costo, 2), 'cargo': round(cargo, 2), 'envio': round(envio, 2),
        'margen': round(resultado_neto, 2), 'margen_pct': round(resultado_neto / venta, 4) if venta else 0,
    })
ordenes.sort(key=lambda o: o['fecha'], reverse=True)

# ---------- ventas moviles de 7 dias (suma de cada dia + los 6 anteriores) ----------
daily_ventas = {}
daily_qty = {}
daily_ordenes = {}
for r in base_ventas_all:
    daily_ventas[r['fecha']] = daily_ventas.get(r['fecha'], 0.0) + r['importe_c']
    daily_qty[r['fecha']] = daily_qty.get(r['fecha'], 0) + r['qty']
    daily_ordenes.setdefault(r['fecha'], set()).add(r['order_id'])

fechas_presentes = sorted(daily_ventas)
if fechas_presentes:
    d0 = date.fromisoformat(fechas_presentes[0])
    d1 = date.fromisoformat(fechas_presentes[-1])
    todas_las_fechas = []
    d = d0
    while d <= d1:
        todas_las_fechas.append(d.isoformat())
        d = date.fromordinal(d.toordinal() + 1)
else:
    todas_las_fechas = []

ventas_moviles_7d = []
for i, f in enumerate(todas_las_fechas):
    ventana_7 = todas_las_fechas[max(0, i - 6):i + 1]
    ventana_30 = todas_las_fechas[max(0, i - 29):i + 1]
    ventas_moviles_7d.append({
        'fecha': f,
        'venta_dia': round(daily_ventas.get(f, 0.0), 2),
        'movil_7d': round(sum(daily_ventas.get(x, 0.0) for x in ventana_7), 2),
        'movil_30d': round(sum(daily_ventas.get(x, 0.0) for x in ventana_30), 2),
        'qty_dia': daily_qty.get(f, 0),
        'qty_movil_7d': sum(daily_qty.get(x, 0) for x in ventana_7),
        'qty_movil_30d': sum(daily_qty.get(x, 0) for x in ventana_30),
        'ordenes_dia': len(daily_ordenes.get(f, ())),
        'ordenes_movil_7d': sum(len(daily_ordenes.get(x, ())) for x in ventana_7),
        'ordenes_movil_30d': sum(len(daily_ordenes.get(x, ())) for x in ventana_30),
    })

visitas = []
if os.path.exists('base_visitas.json'):
    visitas = [
        {'fecha': r['fecha'], 'visitas': r['visitas'], 'compras': r['compras'], 'cvr': r['cvr']}
        for r in json.load(open('base_visitas.json', encoding='utf-8'))
    ]
    visitas.sort(key=lambda r: r['fecha'])

balance_salida = []
if os.path.exists('balance_salida.json'):
    balance_salida = json.load(open('balance_salida.json', encoding='utf-8'))
    balance_salida.sort(key=lambda r: r['fecha'])

output = {
    'pnl': pnl_out, 'productos': productos, 'categorias': categorias, 'envios_tipo': envios_tipo,
    'meses_pivot': meses_pivot, 'categorias_pivot': categorias_pivot_list, 'productos_pivot': productos_pivot_list,
    'envios_pivot': envios_pivot_list, 'ordenes': ordenes, 'ventas_moviles_7d': ventas_moviles_7d,
    'visitas': visitas, 'balance_salida': balance_salida,
}
with open('dashboard_data.json', 'w', encoding='utf-8') as f:
    json.dump(output, f, ensure_ascii=False, separators=(',', ':'))
print('Guardado dashboard_data.json (', len(json.dumps(output)), 'bytes )')

# ---------- notas dinamicas ----------
notes = []
for periodo, m in pnl_out.items():
    if m['parcial']:
        notes.append(f"<li><b>{m['label']}</b> está parcial — todavía no incluye el resto del mes.</li>")
    if m['percepciones'] is None:
        notes.append(f"<li><b>Percepciones y Retenciones</b> de {m['label']} recién se conocen cuando MercadoLibre cierra el período de facturación.</li>")
    if m.get('resultado_neto_estimado') is not None:
        notes.append(f"<li>Los valores con <b>~</b> en {m['label']} (Percepciones, IIBB, Total Impuestos, Resultado Neto, Margen Neto) son un <b>estimado</b> usando el último valor real conocido (mes anterior) — se reemplazan por el valor real cuando cierra el período de facturación y/o se carga el pago de IIBB del mes.</li>")
notes.append("<li>Todo el P&L (Ventas, Cargos, Costos, Envíos, Publicidad, Informativo) sale ahora de las tablas <b>base_ventas / base_envios / base_ads / base_informativa / base_impositiva</b> del Sheet — ya no hay carga manual de estos números.</li>")
notes.append("<li>En \"Rentabilidad por producto\", \"Por categoría\" y \"Envíos por tipo\", el <b>Resultado Neto</b> es Venta − Cargo por venta − Envío − Costo de producto (ya no hay línea de Descuentos: el cargo por venta viene siempre neto, ver base_ventas).</li>")
notes.append("<li>El <b>Costo de producto</b> (COGS) se toma de la planilla de costos, que viene sin IVA, y se le suma 21% para quedar en la misma base que la Venta (que sí incluye IVA) — sin este ajuste el resultado quedaba inflado.</li>")
notes.append("<li>La <b>Publicidad</b> sale de Facturación (lo que Mercado Libre realmente cobra) y se abre en <b>Publicidad Ventas</b> (Product Ads, Display Ads) y <b>Publicidad Página</b> (campaña de Seguidores de Mi página); las anulaciones que hace ML restan. La tabla base_ads con el detalle de clicks/impresiones es informativa y no necesariamente suma igual.</li>")
notes.append("<li><b>Mantenimiento Mi página</b> (costo fijo) y <b>Cargo por devoluciones</b> (costo variable) salen de Facturación, tabla base_cargos_ml.</li>")
notes.append("<li>Se muestran los últimos 3 meses cerrados + el mes en curso; el histórico completo está en el Google Sheet.</li>")

template = open('dashboard_template.html', encoding='utf-8').read()
template = template.replace('__DATA_JSON__', json.dumps(output, ensure_ascii=False))
template = template.replace('__FECHA_ACTUALIZACION__', f'Actualizado {date.today().strftime("%d %b %Y")}')
template = template.replace('<ul id="notes-extra"></ul>', '<ul id="notes-extra">' + ''.join(notes) + '</ul>')

with open('dashboard_output.html', 'w', encoding='utf-8') as f:
    f.write(template)
print('Guardado dashboard_output.html -- listo para publicar con la herramienta Artifact')
