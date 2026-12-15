# -*- coding: utf-8 -*-
"""
motor/resumen.py — Resumen de control del lote: lo que se va a importar, visto de un golpe.

Una sola función (`resumen_control`) alimenta el recuadro "Resumen de control" de la pantalla, el botón
"Copiar resumen" y el bloque de resumen del reporte de texto, para que los tres digan siempre lo mismo.

Secciones 1 a 6 (tipos, condición, moneda, cuentas AD y AB, totales): sobre las filas en estado "ok", con
sus valores actuales (después de cualquier cambio en bloque o edición manual). Los importes salen de
`excel_ventas.importes`, la misma función que llena las columnas I–P del Excel para NewContaSis: en soles,
con los comprobantes en dólares convertidos con su tipo de cambio.

Las filas en Revisar no suman en ningún importe ni total (no van al Excel), pero en las cantidades por
tipo, condición y moneda se indica cuántas hay en Revisar de esa categoría: "0 (+1 en Revisar)".

En el Excel las notas de crédito van en positivo (el tipo 07 indica que restan). En el resumen, el importe
de cada tipo se muestra en positivo y los totales, la condición y la moneda son netos: las NC restan.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal

from .clasificador_ventas import ConfigEmpresa, Fila
from .excel_ventas import importes

TIPOS = (('01', 'Facturas'), ('03', 'Boletas'), ('07', 'Notas de crédito'), ('08', 'Notas de débito'))
CERO = Decimal('0.00')
AVISO_SOLO_XML = ('Se subieron solo XML, sin el Excel de SUNAT del mes: la app no puede detectar boletas o facturas anuladas después de emitidas, porque su XML conserva el monto original. Suba también el Excel de SUNAT (el archivo resultado_*.xlsx del descargador) junto con los XML y vuelva a generar la propuesta.')
_OTROS = ('I', 'K', 'L', 'M', 'O', 'AQ')      # exportación, exonerada, inafecta, ISC, otros tributos, ICBPER


def _m(x: Decimal) -> str:
    """Importe completo: separador de miles y 2 decimales (12,345.67)."""
    return f'{x:,.2f}'


def _n(n: int, singular: str, plural: str) -> str:
    return f'{n} {singular if n == 1 else plural}'


def nota_revisar(d: dict) -> str:
    """'(+1 en Revisar)' si hay filas en Revisar de esa categoría; '' si no hay ninguna."""
    return f"(+{d['rev']} en Revisar)" if d.get('rev') else ''


def cantidad(d: dict) -> str:
    """Cantidad de filas ok con la nota de Revisar al lado: '0 (+1 en Revisar)' o solo '12'."""
    return ' '.join(x for x in (str(d['n']), nota_revisar(d)) if x)


@dataclass
class ResumenControl:
    empresa: str = ''
    ruc: str = ''
    periodo: str = ''
    tipos: list[dict] = field(default_factory=list)        # [{tipo, nombre, n, soles}] siempre 01, 03, 07, 08
    notas: list[dict] = field(default_factory=list)        # [{tipo, id, ref, soles}] NC y ND
    condicion: dict = field(default_factory=dict)          # {'CON': {n, soles}, 'CRE': {n, soles}}
    moneda: dict = field(default_factory=dict)             # {'S': {n, soles}, 'D': {n, usd, soles, tcs}}
    cuentas_ad: list[tuple[str, str, int]] = field(default_factory=list)   # (cuenta, descripción, filas)
    cuentas_ab: list[tuple[str, str, int]] = field(default_factory=list)
    base: Decimal = CERO
    igv: Decimal = CERO
    otros: Decimal = CERO
    total: Decimal = CERO
    estados: dict = field(default_factory=dict)
    alertas: list[str] = field(default_factory=list)

    # ------------------------------------------------------------ textos
    def texto_tc(self) -> str:
        tcs = self.moneda.get('D', {}).get('tcs', [])
        if not tcs:
            return ''
        if len(tcs) == 1:
            return f'TC {tcs[0]:.3f}'
        return f'TC de {min(tcs):.3f} a {max(tcs):.3f} (según la fecha de cada comprobante)'

    def texto_estados(self) -> str:
        e = self.estados
        partes = [f"Para importar: {e['para_importar']} filas en el Excel ({_n(e['comprobantes'], 'comprobante', 'comprobantes')}"
                  + (f" + {_n(e['anulados_exportados'], 'anulado', 'anulados')})" if e['anulados_exportados'] else ')'),
                  f"Revisar: {e['revisar']}", f"Anulados: {e['anulados']}"
                  + (f" ({e['huecos_sin_confirmar']} sin confirmar, no van al Excel)" if e['huecos_sin_confirmar'] else ''),
                  f"XML faltantes: {e['faltantes']}", f"Excluidos: {e['excluidos']}"]
        if e.get('no_procesados'):
            partes.append(f"Archivos no procesados: {e['no_procesados']}")
        return ' · '.join(partes)

    def lineas(self) -> list[str]:
        """El resumen en texto plano, una línea por concepto (botón "Copiar resumen" y reporte)."""
        quien = ' '.join(x for x in (self.empresa, f'(RUC {self.ruc})' if self.ruc else '') if x)
        lin = [' — '.join(x for x in ('Resumen de control', quien, f'periodo {self.periodo}') if x)]
        for t in self.tipos:
            linea = f"{t['nombre']} ({t['tipo']}): {cantidad(t)} · S/ {_m(t['soles'])}"
            notas = [x for x in self.notas if x['tipo'] == t['tipo']]
            if notas:
                linea += ' · ' + ', '.join(f"{x['id']} ({'ref. ' + x['ref'] if x['ref'] else 'sin documento modificado'})" for x in notas)
            lin.append(linea)
        for k, nombre in (('CON', 'Contado'), ('CRE', 'Crédito')):
            d = self.condicion[k]
            lin.append(f"{nombre}: {cantidad(d)} · S/ {_m(d['soles'])}")
        s, d = self.moneda['S'], self.moneda['D']
        lin.append(f"Soles: {cantidad(s)} · S/ {_m(s['soles'])}")
        lin.append(f"Dólares: {cantidad(d)}" + (f" · US$ {_m(d['usd'])} · {self.texto_tc()} · S/ {_m(d['soles'])}" if d['n'] else ''))
        lin.append('Cuenta del debe (AD): ' + ('; '.join(f'{c} {desc}'.strip() + f': {n}' for c, desc, n in self.cuentas_ad) or '—'))
        lin.append('Cuenta de ventas (AB): ' + ('; '.join(f'{c} {desc}'.strip() + f': {n}' for c, desc, n in self.cuentas_ab) or '—'))
        lin.append(f'Base imponible: S/ {_m(self.base)}')
        lin.append(f'IGV: S/ {_m(self.igv)}')
        if self.otros:
            lin.append(f'Exportación, exonerada, inafecta y otros: S/ {_m(self.otros)}')
        lin.append(f'Total: S/ {_m(self.total)} (neto: las notas de crédito restan)')
        lin.append(self.texto_estados())
        lin += [f'Alerta: {a}' for a in self.alertas]
        return lin

    def texto(self) -> str:
        return '\n'.join(self.lineas())


def _signo(f: Fila) -> Decimal:
    return Decimal(-1) if f.tipo == '07' else Decimal(1)


def resumen_control(lote, cfg: ConfigEmpresa, plan=None) -> ResumenControl:
    """Resumen del lote tal como está ahora. `plan` (opcional) agrega la descripción de cada cuenta."""
    desc = (lambda cod: (' '.join(plan.get(cod).descripcion.split()) if plan is not None and plan.get(cod) else ''))
    ok = [f for f in lote.filas if f.estado == 'ok' and f.c is not None]
    r = ResumenControl(empresa=cfg.nombre, ruc=cfg.ruc, periodo=lote.periodo)

    por_tipo = {t: {'tipo': t, 'nombre': nombre, 'n': 0, 'rev': 0, 'soles': CERO} for t, nombre in TIPOS}
    r.condicion = {'CON': {'n': 0, 'rev': 0, 'soles': CERO}, 'CRE': {'n': 0, 'rev': 0, 'soles': CERO}}
    r.moneda = {'S': {'n': 0, 'rev': 0, 'soles': CERO}, 'D': {'n': 0, 'rev': 0, 'usd': CERO, 'soles': CERO, 'tcs': []}}
    ad, ab = Counter(), Counter()
    tcs = set()
    for f in ok:
        m = importes(f, cfg)
        p = abs(m['P'])                                  # importe de la fila, siempre en positivo
        s = _signo(f)
        if f.tipo in por_tipo:
            por_tipo[f.tipo]['n'] += 1
            por_tipo[f.tipo]['soles'] += p
        if f.tipo in ('07', '08'):
            ref = f'{f.ref_serie}-{f.ref_numero}' if f.ref_serie and f.ref_numero else ''
            r.notas.append({'tipo': f.tipo, 'id': f.id, 'ref': ref, 'soles': p})
        cond = r.condicion.get(f.condicion)
        if cond is not None:
            cond['n'] += 1
            cond['soles'] += s * p
        mon = r.moneda['D' if f.moneda == 'D' else 'S']
        mon['n'] += 1
        mon['soles'] += s * p
        if f.moneda == 'D':
            mon['usd'] += s * abs(Decimal(str(f.c.importe_total)))
            if f.tc:
                tcs.add(float(f.tc))
        ad[f.cuenta_total or '(vacía)'] += 1
        ab[f.cuenta_base or '(vacía)'] += 1
        r.base += s * abs(m['J'])
        r.igv += s * abs(m['N'])
        r.otros += s * sum(abs(m[k]) for k in _OTROS)
        r.total += s * p
    # filas en Revisar: solo se cuentan para la nota "(+N en Revisar)"; no suman en importes ni totales
    for f in lote.filas:
        if f.estado != 'revisar' or f.c is None:
            continue
        if f.tipo in por_tipo:
            por_tipo[f.tipo]['rev'] += 1
        if f.condicion in r.condicion:
            r.condicion[f.condicion]['rev'] += 1
        r.moneda['D' if f.moneda == 'D' else 'S']['rev'] += 1
    r.tipos = list(por_tipo.values())
    r.moneda['D']['tcs'] = sorted(tcs)
    orden = lambda cont: sorted(cont.items(), key=lambda x: (-x[1], x[0]))
    r.cuentas_ad = [(c, desc(c), n) for c, n in orden(ad)]
    r.cuentas_ab = [(c, desc(c), n) for c, n in orden(ab)]

    exp = lote.exportables
    huecos = lote.por_estado('hueco_anulado')
    r.estados = {
        'para_importar': len(exp),
        'comprobantes': len(ok),
        'anulados_exportados': len(exp) - len([f for f in exp if f.estado == 'ok']),
        'revisar': len(lote.por_estado('revisar')),
        'anulados': len(lote.por_estado('anulado')) + len(huecos),
        'huecos_sin_confirmar': len([f for f in huecos if not f.confirmado]),
        'faltantes': len(lote.por_estado('faltante')),
        'excluidos': len(lote.por_estado('excluido')),
        'no_procesados': len(lote.no_procesados),
    }

    e = r.estados
    if getattr(lote, 'solo_xml', False):
        r.alertas.append(AVISO_SOLO_XML)
    if e['revisar']:
        r.alertas.append(f"Hay {_n(e['revisar'], 'comprobante', 'comprobantes')} en Revisar: no van al Excel hasta resolverlos.")
    rev = [f for f in lote.filas if f.estado == 'revisar' and f.c is not None]
    en_rev = lambda cond: len([f for f in rev if cond(f)])
    es_nota = lambda f: f.tipo in ('07', '08')
    es_usd = lambda f: f.moneda == 'D'
    n_notas, n_notas_rev = len(r.notas), en_rev(es_nota)
    if n_notas + n_notas_rev:
        r.alertas.append(f"Hay {_n(n_notas + n_notas_rev, 'nota de crédito o débito', 'notas de crédito o débito')}"
                         + (f' ({n_notas_rev} en Revisar)' if n_notas_rev else '') + ': revise el comprobante al que hacen referencia.')
    n_usd, n_usd_rev = r.moneda['D']['n'], en_rev(es_usd)
    if n_usd + n_usd_rev:
        tcs_todos = sorted({float(f.tc) for f in ok + rev if es_usd(f) and f.tc})
        tc_txt = (f'TC {tcs_todos[0]:.3f}' if len(tcs_todos) == 1 else
                  f'TC de {tcs_todos[0]:.3f} a {tcs_todos[-1]:.3f}' if tcs_todos else 'sin tipo de cambio')
        r.alertas.append(f"Hay {_n(n_usd + n_usd_rev, 'comprobante', 'comprobantes')} en dólares, {tc_txt}"
                         + (f' ({n_usd_rev} en Revisar)' if n_usd_rev else '') + ': revise el tipo de cambio.')
    if len(r.cuentas_ad) > 1:
        r.alertas.append('Hay más de una cuenta en el debe (AD): '
                         + ', '.join(f'{c} ({n})' for c, _, n in r.cuentas_ad) + '.')
    return r
