#!/usr/bin/env python3
"""Download Spain's official fuel prices and keep only Shell stations (not Shell Express) with diesel.

Source: Ministerio para la Transicion Ecologica, Geoportal de Gasolineras REST service (open data, updated about
every 30 minutes). Writes data/shell.json, read by index.html. Standard library only, so the GitHub Action needs
no installs.
"""
import json
import os
import sys
import time
import urllib.request

URL = ('https://sedeaplicaciones.minetur.gob.es/ServiciosRESTCarburantes/'
       'PreciosCarburantes/EstacionesTerrestres/')
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'shell.json')
# Shell Express stations the ministry lists under the plain "SHELL" sign: DISA's own list, matched to station ids
EXPRESS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'express_ids.json')


def num(v):
    """'1,459' -> 1.459; '' -> None."""
    v = (v or '').strip().replace(',', '.')
    try:
        return float(v) if v else None
    except ValueError:
        return None


def is_shell(rotulo):
    r = (rotulo or '').upper()
    return 'SHELL' in r and 'EXPRESS' not in r


# The ministry's ids for the two diesels: Gasóleo A habitual and Gasóleo Premium
PRODUCTS = {'4': 'Precio Gasoleo A', '5': 'Precio Gasoleo Premium'}
AGENTS = [
    'shell-diesel (github.com/46Wen/shell-diesel; personal fuel price page)',
    'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36',
]


def get(url, agent):
    req = urllib.request.Request(url, headers={
        'Accept': 'application/json', 'Accept-Language': 'es-ES,es;q=0.9', 'User-Agent': agent})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode('utf-8-sig'))


def by_product(agent):
    """The same list from the smaller per-product queries, joined: what the full one gives for the two diesels."""
    rows = {}
    fecha = None
    for pid, field in PRODUCTS.items():
        raw = get(URL + 'FiltroProducto/' + pid, agent)
        fecha = fecha or raw.get('Fecha')
        for s in raw.get('ListaEESSPrecio') or []:
            row = rows.setdefault(s.get('IDEESS'), dict(s))
            row[field] = s.get('PrecioProducto', '')
    return {'Fecha': fecha, 'ListaEESSPrecio': list(rows.values())}


GEOPORTAL = 'https://geoportalgasolineras.es/geoportal/rest/busquedaEstaciones'


def geoportal(agent):
    """
    The same data from the Geoportal's own search (the map at geoportalgasolineras.es): Shell stations selling to the
    public, one query per diesel, turned into the REST service's rows so main() reads them the same way.
    """
    rows, stamps = {}, []
    for pid, field in PRODUCTS.items():
        body = json.dumps({
            'tipoEstacion': 'EESS', 'idProvincia': None, 'idMunicipio': None, 'idProducto': int(pid), 'rotulo': 'SHELL',
            'eessEconomicas': False, 'conPlanesDescuento': False, 'horarioInicial': '', 'horarioFinal': '', 'calle': '',
            'numero': '', 'codPostal': '', 'tipoVenta': 'P', 'tipoServicio': None, 'idOperador': None, 'nombrePlan': '',
            'idTipoDestinatario': None, 'x0': '', 'y0': '', 'x1': '', 'y1': ''}).encode('utf-8')
        req = urllib.request.Request(GEOPORTAL, data=body, headers={
            'Content-Type': 'application/json; charset=UTF-8', 'Accept': 'application/json', 'User-Agent': agent})
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = json.loads(r.read().decode('utf-8'))
        for x in raw.get('estaciones') or []:
            e = x.get('estacion') or {}
            if e.get('id') is None or x.get('precio') is None:
                continue
            row = rows.setdefault(str(e['id']), {
                'IDEESS': str(e['id']), 'Rótulo': e.get('rotulo') or '', 'Dirección': e.get('direccion') or '',
                'C.P.': e.get('codPostal') or '', 'Localidad': (e.get('localidad') or '').strip(),
                'Municipio': e.get('municipio') or '', 'Provincia': e.get('provincia') or '', 'Horario': e.get('horario') or '',
                'Latitud': str(e.get('coordenadaY_dec', '')), 'Longitud (WGS84)': str(e.get('coordenadaX_dec', ''))})
            row[field] = str(x['precio'])
            try:
                stamps.append(time.strptime('%s %s' % (e.get('fechaPvp'), e.get('horaPvp')), '%d/%m/%Y %H:%M'))
            except (TypeError, ValueError):
                pass
    if len(rows) < 50:
        raise ValueError('Geoportal: only %d stations' % len(rows))
    fecha = time.strftime('%d/%m/%Y %H:%M:%S', max(stamps)) if stamps else None
    return {'Fecha': fecha, 'ListaEESSPrecio': list(rows.values())}


def fetch():
    """
    The ministry's REST service; when it answers with errors (503 for everyone from 2 December 2026), the Geoportal's
    own search, then the REST service's per-product queries and another User-Agent.
    """
    ways = [('full', AGENTS[0]), ('geoportal', AGENTS[0]), ('by product', AGENTS[0]),
            ('full', AGENTS[1]), ('geoportal', AGENTS[1])]
    do = {'full': lambda a: get(URL, a), 'geoportal': geoportal, 'by product': by_product}
    last = None
    for attempt in range(3):
        for name, agent in ways:
            try:
                raw = do[name](agent)
                print('downloaded (%s, agent %d, try %d)' % (name, AGENTS.index(agent) + 1, attempt + 1))
                return raw
            except Exception as e:  # the services are sometimes unavailable (503)
                last = e
                print('%s, agent %d: %s' % (name, AGENTS.index(agent) + 1, e))
                time.sleep(5)
        time.sleep(30 * (attempt + 1))
    raise SystemExit('could not download the prices: %s' % last)


def main():
    try:
        with open(EXPRESS, encoding='utf-8') as f:
            express = set(json.load(f)['ids'])
    except (OSError, ValueError, KeyError):
        express = set()
    raw = fetch()
    rows = raw.get('ListaEESSPrecio') or []
    out = []
    for s in rows:
        if not is_shell(s.get('Rótulo')) or s.get('IDEESS') in express:
            continue
        lat, lon = num(s.get('Latitud')), num(s.get('Longitud (WGS84)'))
        ga, gp = num(s.get('Precio Gasoleo A')), num(s.get('Precio Gasoleo Premium'))
        if lat is None or lon is None or (ga is None and gp is None):
            continue
        out.append({
            'id': s.get('IDEESS'),
            'n': (s.get('Rótulo') or '').strip(),
            'a': (s.get('Dirección') or '').strip(),
            'cp': (s.get('C.P.') or '').strip(),
            'loc': (s.get('Localidad') or '').strip(),
            'mun': (s.get('Municipio') or '').strip(),
            'prov': (s.get('Provincia') or '').strip(),
            'h': (s.get('Horario') or '').strip(),
            'lat': round(lat, 6), 'lon': round(lon, 6),
            'ga': ga, 'gp': gp,
        })
    if len(out) < 50:
        # a broken download must never replace good data with an almost empty file
        raise SystemExit('only %d Shell stations found in %d rows; not writing' % (len(out), len(rows)))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump({'fecha': raw.get('Fecha'), 'updated': int(time.time()), 'stations': out}, f,
                  ensure_ascii=False, separators=(',', ':'))
    print('%d Shell stations (no Express) of %d, prices of %s' % (len(out), len(rows), raw.get('Fecha')))


if __name__ == '__main__':
    sys.exit(main())
