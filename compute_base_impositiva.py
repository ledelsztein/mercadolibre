"""
Arma la tabla "base_impositiva": una fila por percepcion/retencion individual
(Facturacion, marketplace TAXES, grupos ML y MP), para poder ver mes a mes
que se esta pagando por jurisdiccion/impuesto.

Las percepciones se facturan TODAS JUNTAS el dia que cierra cada periodo de
Facturacion (corre del 7 de un mes al 6 del siguiente, se factura el 7 del
mes que sigue) -- no hay una fecha por venta, la "Fecha" de cada fila es la
fecha de esa facturacion. Por eso esta tabla solo tiene sentido para
PERIODOS CERRADOS -- mientras un periodo sigue abierto, un scan completo del
mismo es inestable (ver mercadolibre-pnl-pipeline en memoria) y no hay
alternativa por-orden como con CORE (estas entradas no tienen sales_info).

Uso:
    python compute_base_impositiva.py <period_key> [<period_key> ...]
    python compute_base_impositiva.py 2026-05-01 2026-06-01 2026-07-01

Escribe base_impositiva.json (lista de registros; se reescribe entera cada
corrida, ya que los periodos cerrados no cambian).
"""
import json
import os
import sys
import time

import requests
from dotenv import load_dotenv

load_dotenv()


def refresh_token():
    token_data = json.load(open('token.json'))
    r = requests.post('https://api.mercadolibre.com/oauth/token', data={
        'grant_type': 'refresh_token',
        'client_id': os.environ['ML_CLIENT_ID'],
        'client_secret': os.environ['ML_CLIENT_SECRET'],
        'refresh_token': token_data['refresh_token'],
    })
    r.raise_for_status()
    token_data = r.json()
    json.dump(token_data, open('token.json', 'w'), indent=2)
    return token_data['access_token']


def get_token():
    token_data = json.load(open('token.json'))
    headers = {'Authorization': f'Bearer {token_data["access_token"]}'}
    r = requests.get('https://api.mercadolibre.com/users/me', headers=headers)
    if r.status_code == 401:
        return refresh_token()
    return token_data['access_token']


TOKEN = get_token()
HEADERS = {'Authorization': f'Bearer {TOKEN}'}


def get(url, params=None):
    global TOKEN, HEADERS
    for _ in range(10):
        r = requests.get(url, headers=HEADERS, params=params)
        if r.status_code == 401:
            TOKEN = refresh_token()
            HEADERS = {'Authorization': f'Bearer {TOKEN}'}
            continue
        if r.status_code == 200:
            return r.json()
        time.sleep(15)  # 429 (5 req/min) u otro error transitorio
    raise RuntimeError(f'GET {url} {params} fallo: {r.status_code} {r.text[:200]}')


DETAILS = 'https://api.mercadolibre.com/billing/integration/periods/key/{pk}/group/{g}/details'


def fetch_billing_once(period_key, group):
    """Mismo esquema que compute_base_ads.py (2026-11-26): paginacion por offset
    y reintento de paginas cortas. Con from_id/last_id y sin offset la API
    devolvia paginas cortas, y desde dic-2026 directamente total=0 para los
    periodos cerrados (por eso base_impositiva se quedo en el periodo 2026-11-01).
    Rate limit: 5 req/min."""
    by_id = {}
    offset = 0
    reported_total = None
    url = DETAILS.format(pk=period_key, g=group)
    while True:
        params = {'document_type': 'BILL', 'limit': 150, 'offset': offset}
        d = get(url, params)
        if reported_total is None:
            reported_total = d.get('total', 0)
        page = d.get('results', [])
        for _retry in range(4):
            if len(page) >= 150 or offset + len(page) >= (reported_total or 0):
                break
            time.sleep(13)
            p2 = get(url, params).get('results', [])
            seen = {e.get('charge_info', {}).get('detail_id') for e in page}
            page = page + [e for e in p2 if e.get('charge_info', {}).get('detail_id') not in seen]
        for e in page:
            did = e.get('charge_info', {}).get('detail_id')
            if did is not None:
                by_id[did] = e
        if not page:
            break
        offset += 150 if len(page) >= 150 else len(page)
        if offset >= (reported_total or 0):
            break
        time.sleep(13)
    if reported_total and len(by_id) < reported_total:
        return None, reported_total
    return by_id, reported_total


def expected_count(period_key, group):
    """Suma de count_details de las facturas (BILL) del periodo. Desde nov-2026
    la cuenta factura a dos personerias juridicas -> mas de una factura por
    periodo. Sirve de control: si el detalle trae menos lineas, algo fallo."""
    d = get(f'https://api.mercadolibre.com/billing/integration/periods/key/{period_key}/documents',
            {'group': group, 'document_type': 'BILL', 'limit': 50})
    docs = d.get('results', [])
    for doc in docs:
        print(f"  factura {(doc.get('files') or [{}])[0].get('reference_number')}: "
              f"{doc.get('count_details')} lineas, ${doc.get('amount'):,.2f}")
    return sum(doc.get('count_details') or 0 for doc in docs)


def fetch_billing(period_key, group):
    esperado = expected_count(period_key, group)
    for attempt in range(4):
        by_id, total = fetch_billing_once(period_key, group)
        if by_id is not None and len(by_id) >= esperado:
            return by_id
        print(f'  (billing {period_key}/{group}: {0 if by_id is None else len(by_id)} lineas, '
              f'esperadas {esperado} segun facturas -- reintentando)')
        time.sleep(15)
    raise RuntimeError(f'No se pudo traer un conteo consistente de billing para {period_key}/{group} '
                        f'-- si el periodo sigue abierto es normal, no se puede usar para base_impositiva')


if __name__ == '__main__':
    period_keys = sys.argv[1:]
    if not period_keys:
        print('Uso: python compute_base_impositiva.py <period_key> [<period_key> ...]')
        print('  (solo periodos CERRADOS -- un periodo abierto va a fallar el chequeo de consistencia)')
        sys.exit(1)

    nuevos = []
    for pk in period_keys:
        for group in ['ML', 'MP']:
            print(f'Trayendo {pk}/{group}...')
            entries = fetch_billing(pk, group)
            tax_entries = [e for e in entries.values() if e['marketplace_info']['marketplace'] == 'TAXES']
            print(f'  {len(tax_entries)} percepciones/retenciones encontradas')
            for e in tax_entries:
                ci = e['charge_info']
                nuevos.append({
                    'fecha': ci['creation_date_time'][:10],
                    'grupo': group,
                    'categoria': ci['transaction_detail'].strip(),
                    'detalle': f"doc {e['document_info']['document_id']}" if e.get('document_info') else '',
                    'importe': ci['detail_amount'],
                    'period_key': pk,
                })

    # merge: se reemplazan solo los periodos pedidos en esta corrida, se
    # conservan intactos los que ya estaban guardados de corridas anteriores
    # (antes esto SOBREESCRIBIA todo el archivo -- si se pasaba un solo
    # period_key nuevo se perdian los periodos ya cargados).
    registros = []
    if os.path.exists('base_impositiva.json'):
        registros = json.load(open('base_impositiva.json', encoding='utf-8'))
    registros = [r for r in registros if r['period_key'] not in period_keys] + nuevos

    json.dump(registros, open('base_impositiva.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    print(f'Guardado base_impositiva.json ({len(registros)} registros)')
