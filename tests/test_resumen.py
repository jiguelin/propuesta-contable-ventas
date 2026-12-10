# -*- coding: utf-8 -*-
"""Resumen de control: un lote con factura, boleta, nota de crédito, venta en dólares y venta al crédito.
Verifica cantidades, importes en soles, la cuenta del debe (AD) antes y después de un cambio en bloque a 1011,
y que el reporte de texto use exactamente el mismo resumen."""
from decimal import Decimal

import pytest

from conftest import ESTUDIO
from fabrica import comprobante
from motor.excel_ventas import generar_reporte
from motor.proceso import aplicar_cambio
from motor.resumen import resumen_control

TC = Decimal('3.362')          # tipo de cambio del 10/09/2026 en el PDF de prueba
ITEM = 'SERVICIO DE ASESORIA CONTABLE'


@pytest.fixture
def lote_mixto(correr):
    arch = [
        ('f1.xml', comprobante('F001-1', items=((ITEM, 100.0, 'ZZ'),))),                               # S/ 118 contado
        ('b1.xml', comprobante('B001-1', tipo='03', cli_doc='45678912', cli_scheme='1', cli_nombre='JUAN PEREZ',
                               items=((ITEM, 50.0, 'ZZ'),))),                                          # S/ 59 contado
        ('nc.xml', comprobante('FC01-1', fecha='2026-09-12', tipo='07', nc_ref=('F001-1', '01', '2026-09-10'),
                               items=((ITEM, 20.0, 'ZZ'),))),                                          # S/ 23.60
        ('usd.xml', comprobante('F001-2', moneda='USD', items=((ITEM, 1000.0, 'ZZ'),))),              # US$ 1,180 contado
        ('cre.xml', comprobante('F001-3', forma_pago='Credito', items=((ITEM, 500.0, 'ZZ'),))),       # S/ 590 crédito
    ]
    return correr(ESTUDIO, 'servicios', arch)


def test_cantidades_e_importes(lote_mixto):
    lote, ctx = lote_mixto
    r = resumen_control(lote, ctx.cfg, ctx.plan)
    usd_soles = (Decimal('1180') * TC).quantize(Decimal('0.01'))                   # 3,967.16
    tipos = {t['tipo']: (t['n'], t['soles']) for t in r.tipos}
    assert tipos == {'01': (3, Decimal('708.00') + usd_soles), '03': (1, Decimal('59.00')),
                     '07': (1, Decimal('23.60')), '08': (0, Decimal('0.00'))}
    assert [(x['id'], x['ref']) for x in r.notas] == [('FC01-1', 'F001-1')]
    # condición y moneda: netos (la nota de crédito resta)
    assert (r.condicion['CON']['n'], r.condicion['CON']['soles']) == (3, Decimal('177.00') + usd_soles)
    assert (r.condicion['CRE']['n'], r.condicion['CRE']['soles']) == (2, Decimal('566.40'))
    assert (r.moneda['S']['n'], r.moneda['S']['soles']) == (4, Decimal('743.40'))
    d = r.moneda['D']
    assert (d['n'], d['usd'], d['soles'], d['tcs']) == (1, Decimal('1180.00'), usd_soles, [3.362])
    # totales completos y netos
    assert r.base == Decimal('3992.00') and r.igv == Decimal('718.56') and r.otros == 0
    assert r.total == Decimal('4710.56') == r.base + r.igv
    assert r.cuentas_ab == [('7032101', r.cuentas_ab[0][1], 5)]
    e = r.estados
    assert (e['para_importar'], e['comprobantes'], e['revisar'], e['anulados'], e['faltantes'], e['excluidos']) == (5, 5, 0, 0, 0, 0)


def test_cuenta_del_debe_antes_y_despues_de_cambio_en_bloque(lote_mixto):
    lote, ctx = lote_mixto
    antes = resumen_control(lote, ctx.cfg, ctx.plan)
    assert {c: n for c, _, n in antes.cuentas_ad} == {'1011': 2, '1012': 1, '1212': 2}
    assert any('más de una cuenta en el debe' in a for a in antes.alertas)
    assert any('nota de crédito' in a for a in antes.alertas) and any('dólares' in a for a in antes.alertas)
    for f in lote.por_estado('ok'):                                                  # cambio en bloque: Todas → 1011
        aplicar_cambio(f, ctx, cuenta_total='1011')
    despues = resumen_control(lote, ctx.cfg, ctx.plan)
    assert [(c, n) for c, _, n in despues.cuentas_ad] == [('1011', 5)]
    assert not any('más de una cuenta' in a for a in despues.alertas)
    assert despues.total == antes.total                                               # cambiar AD no cambia importes
    assert 'Cuenta del debe (AD): 1011 CAJA MN: 5' in despues.texto()


def test_texto_plano_y_reporte_usan_el_mismo_resumen(lote_mixto):
    lote, ctx = lote_mixto
    r = resumen_control(lote, ctx.cfg, ctx.plan)
    lineas = r.lineas()
    assert 'Total: S/ 4,710.56 (neto: las notas de crédito restan)' in lineas
    assert 'Notas de crédito (07): 1 · S/ 23.60 · FC01-1 (ref. F001-1)' in lineas
    assert 'Dólares: 1 · US$ 1,180.00 · TC 3.362 · S/ 3,967.16' in lineas
    assert all('…' not in x for x in lineas)
    reporte = generar_reporte(lote, ctx.cfg, ctx.plan)
    for x in lineas[1:]:
        assert f'  {x}' in reporte


def test_revisar_y_anulados_en_estados_y_alertas(correr):
    from fabrica import baja
    arch = [('f1.xml', comprobante('F001-1')), ('f3.xml', comprobante('F001-3', fecha='2026-09-11')),
            ('ra.xml', baja([('01', 'F001', 3)])),
            ('otro.xml', comprobante('F001-9', ruc_emisor='20999999999'))]                 # de otra empresa: excluido
    lote, ctx = correr(ESTUDIO, 'servicios', arch)
    lote.filas[0].estado, lote.filas[0].motivo = 'revisar', 'prueba'
    r = resumen_control(lote, ctx.cfg, ctx.plan)
    e = r.estados
    assert e['revisar'] == 1 and e['anulados'] >= 1 and e['excluidos'] == 1
    assert e['para_importar'] == e['comprobantes'] + e['anulados_exportados']
    assert any('en Revisar' in a for a in r.alertas)


def test_nc_y_dolares_en_revisar_se_indican_sin_sumar(correr):
    """Una NC (sin documento modificado) y una venta en dólares en Revisar: las cantidades dicen
    "0 (+1 en Revisar)" y los importes y totales son los mismos que sin esas dos filas."""
    from motor.resumen import cantidad
    solo = [('f1.xml', comprobante('F001-1', items=((ITEM, 100.0, 'ZZ'),))),                       # S/ 118 contado
            ('f3.xml', comprobante('F001-3', forma_pago='Credito', items=((ITEM, 500.0, 'ZZ'),)))]  # S/ 590 crédito
    base_lote, ctx = correr(ESTUDIO, 'servicios', solo)
    base = resumen_control(base_lote, ctx.cfg, ctx.plan)

    arch = solo + [('nc.xml', comprobante('FC01-1', fecha='2026-09-12', tipo='07', items=((ITEM, 20.0, 'ZZ'),))),
                   ('usd.xml', comprobante('F001-2', moneda='USD', items=((ITEM, 1000.0, 'ZZ'),)))]
    lote, ctx = correr(ESTUDIO, 'servicios', arch)
    nc = next(f for f in lote.filas if f.id == 'FC01-1')
    assert nc.estado == 'revisar' and nc.motivo == 'Nota sin documento modificado'
    usd = next(f for f in lote.filas if f.id == 'F001-2')
    usd.estado, usd.motivo = 'revisar', 'prueba: confirmar el tipo de cambio'
    r = resumen_control(lote, ctx.cfg, ctx.plan)

    tipos = {t['tipo']: t for t in r.tipos}
    assert cantidad(tipos['07']) == '0 (+1 en Revisar)' and tipos['07']['soles'] == 0
    assert cantidad(tipos['01']) == '2 (+1 en Revisar)'                     # la factura en dólares
    assert cantidad(tipos['03']) == '0' and cantidad(tipos['08']) == '0'     # sin Revisar: nada extra
    assert cantidad(r.moneda['D']) == '0 (+1 en Revisar)' and r.moneda['D']['usd'] == 0
    assert cantidad(r.moneda['S']) == '2 (+1 en Revisar)'                    # la NC en soles
    assert cantidad(r.condicion['CON']) == '1 (+1 en Revisar)'               # la venta en dólares, al contado
    assert cantidad(r.condicion['CRE']) == '1 (+1 en Revisar)'               # la NC
    # los importes y totales no cambian: solo cuentan las filas ok
    assert (r.base, r.igv, r.total) == (base.base, base.igv, base.total) == (Decimal('600.00'), Decimal('108.00'), Decimal('708.00'))
    assert [(t['tipo'], t['soles']) for t in r.tipos] == [(t['tipo'], t['soles']) for t in base.tipos]
    assert r.condicion['CON']['soles'] == base.condicion['CON']['soles'] == Decimal('118.00')
    # el mismo texto en "Copiar resumen" y en el reporte
    lineas = r.lineas()
    assert 'Notas de crédito (07): 0 (+1 en Revisar) · S/ 0.00' in lineas
    assert 'Dólares: 0 (+1 en Revisar)' in lineas
    assert 'Contado: 1 (+1 en Revisar) · S/ 118.00' in lineas
    reporte = generar_reporte(lote, ctx.cfg, ctx.plan)
    assert '  Notas de crédito (07): 0 (+1 en Revisar) · S/ 0.00' in reporte and '  Dólares: 0 (+1 en Revisar)' in reporte
