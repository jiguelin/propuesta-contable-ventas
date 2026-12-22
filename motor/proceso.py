# -*- coding: utf-8 -*-
"""
motor/proceso.py — Procesa un lote (una empresa + un mes) sin tocar la base de datos.

  lectura (XML/ZIP) → filtros (empresa, periodo, duplicados) → clasificación → bajas (RA/RC)
  → huecos de correlativos → anticipos aplicados (asiento complementario) → validaciones
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP

from .clasificador_ventas import (TIPOS_VENTA, ConfigEmpresa, Contexto, Fila, centro_costos, clasificar, clave,
                                  concepto_de_cuenta, cuenta_total, glosa_de, separar)
from .conceptos import CONCEPTOS
from .correlativos import buscar_huecos, id_normal
from .lector import Lectura

D2 = Decimal('0.01')


@dataclass
class Lote:
    ruc: str
    periodo: str                                          # AAAA-MM
    filas: list[Fila] = field(default_factory=list)
    no_procesados: list[tuple[str, str]] = field(default_factory=list)
    anticipos: list[dict] = field(default_factory=list)   # asientos complementarios Debe 1221 / Haber 70
    entidades_nuevas: list[dict] = field(default_factory=list)
    bloqueos: list[str] = field(default_factory=list)
    resumen: list[str] = field(default_factory=list)       # qué aportó el XML y qué el Excel
    solo_xml: bool = False                                 # XML sin el Excel de SUNAT: no se ven las anulaciones
    otros_meses: dict = field(default_factory=dict)        # {'2026-11': 5}: comprobantes de otro mes (excluidos)
    en_periodo: int = 0                                    # comprobantes del mes elegido (cualquier estado)

    def por_estado(self, *estados: str) -> list[Fila]:
        return [f for f in self.filas if f.estado in estados]

    @property
    def exportables(self) -> list[Fila]:
        return [f for f in self.filas if f.exportable]


def _fila_anulada(f: Fila, ctx: Contexto, motivo: str, estado: str = 'anulado'):
    cfg = ctx.cfg
    f.estado, f.motivo = estado, motivo
    f.cli_tipo, f.cli_doc, f.cli_nombre, f.cli_origen = '0', cfg.codigo_anulado, cfg.nombre_anulado, 'anulado'
    f.condicion = 'CRE'
    f.es_anticipo = False
    if not f.cuenta_base:
        venta = 'SERVICIO_LOCAL' if cfg.actividad == 'servicios' else ('VENTA_PT_LOCAL' if cfg.actividad == 'industrial' else 'VENTA_MERCADERIA_LOCAL')
        d = ctx.cuenta_de(venta) or ctx.cuenta_de('VENTA_MERCADERIA_LOCAL') or ctx.cuenta_de('SERVICIO_LOCAL')
        f.cuenta_base = (d.hojas[0] if d.es_grupo else d.cuenta) if d else ''
        f.concepto = venta
    f.cuenta_total = cuenta_total(f, ctx)
    if f.tc is None:
        f.tc, f.tc_exacto = ctx.tc.valor(f.fecha, cfg.tc_tipo)
    f.medio_pago, f.glosa, f.confianza = '', 'ANULADO', 100
    f.fecha_venc = f.fecha
    f.centro_costos = centro_costos(f, ctx)


def cuadre(f: Fila) -> Decimal:
    """Diferencia P − (I+J+K+L+M+N+O+AQ) en la moneda del comprobante."""
    c = f.c
    suma = c.exportacion + c.gravadas + c.exoneradas + c.inafectas + c.isc + c.igv + c.otros_tributos + c.otros_cargos + c.icbper
    return (c.importe_total - suma).quantize(D2)


def procesar(ctx: Contexto, periodo: str, lectura: Lectura, ultimo_previo: dict | None = None) -> Lote:
    cfg: ConfigEmpresa = ctx.cfg
    lote = Lote(cfg.ruc, periodo, no_procesados=list(lectura.no_procesados), resumen=list(lectura.resumen),
                solo_xml=bool(lectura.comprobantes) and not lectura.con_excel)

    # ------------------------------------------------------------ 1. filtros
    validos, vistos = [], {}
    for c in lectura.comprobantes:
        if c.origen == 'excel' and not c.ruc_emisor:
            c.ruc_emisor = cfg.ruc                      # el Excel es de la empresa elegida (no trae el RUC emisor)
        serie, num = separar(c.serie_numero)
        f = Fila(clave(c.tipo_codigo, serie, num or 0), c.tipo_codigo, serie, num or 0, c.fecha_emision, c=c)
        if c.error:
            f.estado, f.motivo = 'excluido', c.error
        elif c.ruc_emisor != cfg.ruc:
            f.estado, f.motivo = 'excluido', f'El emisor {c.ruc_emisor} no es la empresa (¿es una compra o de otra empresa?)'
        elif c.tipo_codigo not in TIPOS_VENTA:
            f.estado, f.motivo = 'excluido', f'Tipo de comprobante {c.tipo_codigo} no va al registro de ventas'
        elif (c.fecha_emision or '')[:7] != periodo:
            f.estado, f.motivo = 'excluido', f'Fuera de periodo ({(c.fecha_emision or "")[:7]})'
        elif num is None:
            f.estado, f.motivo = 'excluido', f'Serie-número ilegible: {c.serie_numero}'
        elif f.clave in vistos:
            f.estado, f.motivo = 'excluido', f'Duplicado (ya se leyó en {vistos[f.clave]})'
        if f.estado == 'excluido':
            f.cli_nombre = c.nombre_cliente[:60]
            lote.filas.append(f)
            continue
        vistos[f.clave] = c.archivo or c.serie_numero
        validos.append(c)

    # ------------------------------------------------------------ 2. anticipos referenciados en el lote
    anticipos_ref: dict[str, str] = {}
    for c in validos:
        for a in c.anticipos_aplicados:
            anticipos_ref.setdefault(id_normal(a['id']), c.serie_numero)

    # ------------------------------------------------------------ 3. clasificación (NC/ND al final para heredar la cuenta)
    por_id: dict[str, Fila] = {}
    for c in sorted(validos, key=lambda x: (x.tipo_codigo in ('07', '08'), x.fecha_emision, x.serie_numero)):
        f = clasificar(c, ctx, anticipos_ref, por_id)
        por_id[id_normal(c.serie_numero)] = f
        dif = cuadre(f)
        if abs(dif) > Decimal('0.01') and f.estado == 'ok':
            f.estado, f.motivo = 'revisar', f'No cuadra: total − suma de importes = {dif}'
        lote.filas.append(f)

    # ------------------------------------------------------------ 3b. condición de las filas que vienen solo del Excel
    _condicion_desde_xml(lote, ctx)
    _cuenta_desde_xml(lote, ctx)
    for f in lote.filas:
        if f.estado == 'excluido' and f.motivo.startswith('Fuera de periodo') and f.c is not None:
            mes = (f.c.fecha_emision or '')[:7] or '?'
            lote.otros_meses[mes] = lote.otros_meses.get(mes, 0) + 1
    lote.en_periodo = len([f for f in lote.filas if f.c is not None and f.estado != 'excluido'])

    # ------------------------------------------------------------ 4. bajas (Comunicación de Baja / Resumen diario)
    for b in lectura.bajas:
        k = clave(b.tipo, b.serie, b.numero)
        existente = next((f for f in lote.filas if f.clave == k and f.estado != 'excluido'), None)
        if existente:
            _fila_anulada(existente, ctx, f'Anulado según {b.fuente}')
        elif (b.fecha or '')[:7] == periodo:
            f = Fila(k, b.tipo, b.serie, b.numero, b.fecha)
            _fila_anulada(f, ctx, f'Anulado según {b.fuente} (sin XML del comprobante)')
            lote.filas.append(f)

    # ------------------------------------------------------------ 5. huecos de correlativos
    docs = [(f.tipo, f.serie, f.numero, f.fecha) for f in lote.filas if f.estado != 'excluido']
    for h in buscar_huecos(docs, anticipos_ref, ultimo_previo):
        f = Fila(clave(h.tipo, h.serie, h.numero), h.tipo, h.serie, h.numero, h.fecha)
        if h.clase == 'faltante':
            f.estado, f.motivo = 'faltante', h.motivo
            f.glosa = 'XML FALTANTE'
        else:
            _fila_anulada(f, ctx, h.motivo, estado='hueco_anulado')
        lote.filas.append(f)

    # ------------------------------------------------------------ 6. anticipos aplicados → asiento complementario
    calcular_anticipos(lote, ctx)

    # ------------------------------------------------------------ 7. bloqueos
    faltan = [k for k, con in CONCEPTOS.items() if con.obligatorio and not ctx.cuenta_de(k)]
    if not ctx.plan.cuentas:
        lote.bloqueos.append('La empresa no tiene plan de cuentas cargado.')
    if faltan:
        lote.bloqueos.append('Mapa de conceptos incompleto: ' + ', '.join(faltan))
    sin_tc = sorted({f.fecha for f in lote.filas if f.estado in ('ok', 'revisar', 'anulado', 'hueco_anulado') and f.tc is None})
    if sin_tc:
        lote.bloqueos.append('Falta el tipo de cambio de: ' + ', '.join(sin_tc[:10]) + (' …' if len(sin_tc) > 10 else '') +
                             '. Suba el PDF de SUNAT del mes.')
    lote.entidades_nuevas = list(ctx.exterior.nuevos)
    lote.filas.sort(key=lambda f: ({'ok': 0, 'revisar': 0, 'anulado': 0, 'hueco_anulado': 0, 'faltante': 1, 'excluido': 2}[f.estado],
                                   f.fecha or '', f.tipo, f.serie, f.numero))
    return lote


def calcular_anticipos(lote: Lote, ctx: Contexto):
    """Por cada comprobante final que descuenta anticipos: Debe 1221 / Haber 70 por la base del anticipo."""
    lote.anticipos = []
    por_id = {f.id: f for f in lote.filas if f.c is not None and f.estado != 'excluido'}
    d_ant = ctx.cuenta_de('ANTICIPO_RECIBIDO')
    cta_ant = (d_ant.hojas[0] if d_ant and d_ant.es_grupo else (d_ant.cuenta if d_ant else ''))
    for f in lote.filas:
        c = f.c
        if c is None or f.estado not in ('ok', 'revisar') or not c.anticipos_aplicados:
            continue
        tasa = c.tasa_igv if c.igv else Decimal(0)
        k = Decimal(str(f.tc)) if (f.moneda == 'D' and ctx.cfg.usd_en_soles and f.tc) else Decimal(1)
        for a in c.anticipos_aplicados:
            aid = id_normal(a['id'])
            monto = Decimal(a['monto'])
            base = (monto / (1 + tasa / 100)).quantize(D2, ROUND_HALF_UP) if tasa else monto
            orig = por_id.get(aid)
            registrado = ''
            if orig is not None:
                registrado = orig.cuenta_base
                origen = 'mismo lote'
            elif ctx.buscar_original:
                s, n = separar(aid)
                o = ctx.buscar_original('03' if s.startswith('B') else '01', s, n or 0) if n else None
                registrado = (o or {}).get('cuenta_base', '')
                origen = f"lote {(o or {}).get('periodo', '')}" if o else 'sin registro en la app'
            else:
                origen = 'sin registro en la app'
            if registrado and cta_ant and not registrado.startswith(cta_ant[:3]):
                accion = f'El anticipo se registró en {registrado}: no corresponde el asiento (ya está en ventas)'
                proponer = False
            else:
                accion = 'Registrar asiento complementario' + ('' if registrado else ' (verifique que el anticipo se registró en 1221)')
                proponer = True
            lote.anticipos.append({
                'final': f.id, 'fecha': f.fecha, 'anticipo': aid, 'monto_anticipo': monto, 'base': base,
                'base_soles': (base * k).quantize(D2, ROUND_HALF_UP), 'moneda': f.moneda,
                'debe': cta_ant, 'haber': f.cuenta_base, 'origen': origen, 'proponer': proponer, 'accion': accion,
            })


def _cuenta_desde_xml(lote: Lote, ctx: Contexto):
    """Las filas que vienen solo del Excel no traen ítems: su cuenta de ventas sale de la actividad, con
    confianza baja. Si las ventas del mes con XML del mismo cliente (o, si no hay, todas) usan una sola cuenta,
    se toma esa cuenta: es la mejor pista que hay y deja la fila lista (caso dic. 2026: 12 facturas con XML en
    7032101 y 15 solo en el Excel que quedaban en Revisar sin forma de confirmarlas)."""
    def es_venta(f):
        return (f.c is not None and f.tipo in ('01', '03') and not f.es_anticipo and f.cuenta_base
                and not (f.concepto or '').startswith(('EXPORT', 'ANTICIPO')))
    xml = [f for f in lote.filas if es_venta(f) and f.c.origen == 'xml' and f.estado == 'ok']
    por_cliente: dict[str, set] = {}
    for f in xml:
        por_cliente.setdefault(f.cli_doc, set()).add(f.cuenta_base)
    todas = {f.cuenta_base for f in xml}
    for f in lote.filas:
        if not es_venta(f) or f.c.origen != 'excel' or f.origen != 'actividad' or f.estado not in ('ok', 'revisar'):
            continue
        cli = por_cliente.get(f.cli_doc, set())
        if len(cli) == 1:
            cuenta, conf, mot = next(iter(cli)), 90, 'como sus otras ventas del mes con XML'
        elif not cli and len(todas) == 1:
            cuenta, conf, mot = next(iter(todas)), 85, 'como todas las demás ventas del mes con XML'
        else:
            continue
        if not ctx.plan.get(cuenta):
            continue
        f.cuenta_base, f.origen, f.confianza = cuenta, 'lote', max(f.confianza, conf)
        f.explicacion = f'Cuenta {cuenta} {mot}'
        f.concepto = concepto_de_cuenta(cuenta, ctx) or f.concepto
        f.glosa = glosa_de(f, ctx.cfg.glosa_detalle)
        f.centro_costos = centro_costos(f, ctx)
        f.avisos.append(f'Cuenta {cuenta} {mot} (el Excel no trae el detalle)')
        if f.estado == 'revisar' and f.motivo.startswith('Confianza baja'):
            f.estado, f.motivo = 'ok', ''


def _condicion_desde_xml(lote: Lote, ctx: Contexto):
    """El Excel no siempre trae contado/crédito. Para las facturas que vienen solo del Excel se usa lo que dicen
    los XML del mismo cliente en el mes; si no hay, lo que dicen todos los XML de facturas del mes (si coinciden)."""
    xml = [f for f in lote.filas if f.c is not None and f.c.origen == 'xml' and f.tipo == '01'
           and f.estado != 'excluido' and f.c.forma_pago]
    por_cliente: dict[str, set] = {}
    for f in xml:
        por_cliente.setdefault(f.cli_doc, set()).add(f.condicion)
    todas = {f.condicion for f in xml}
    for f in lote.filas:
        c = f.c
        if c is None or c.origen != 'excel' or c.forma_pago or f.tipo != '01' or f.estado == 'excluido':
            continue
        cli = por_cliente.get(f.cli_doc, set())
        if len(cli) == 1:
            cond, mot = next(iter(cli)), 'como sus otras facturas del mes con XML'
        elif not cli and len(todas) == 1:
            cond, mot = next(iter(todas)), 'como las demás facturas del mes con XML'
        else:
            continue
        if cond != f.condicion:
            aplicar_cambio(f, ctx, condicion=cond)
        f.avisos.append(f'{"Contado" if cond == "CON" else "Crédito"} {mot}')


def _cambiar_referencia(f: Fila, ctx: Contexto, doc_ref: str, original: Fila | None = None):
    """NC/ND: la persona escribe el comprobante que modifica (p. ej. B003-7203). Se completan tipo y fecha con el
    original del lote o de lotes anteriores y, si no se cambió a mano, se hereda su cuenta de ventas."""
    rs, rn = separar((doc_ref or '').strip().upper().replace(' ', '-'))
    if not rs or not rn:
        f.ref_serie = f.ref_numero = f.ref_tipo = f.ref_fecha = ''
        f.estado, f.motivo = 'revisar', 'Nota sin documento modificado'
        return
    f.ref_serie, f.ref_numero = rs, str(rn)
    f.ref_tipo = original.tipo if original is not None else ('03' if rs[:1] == 'B' else '01')
    orig_dict = None
    if original is None and ctx.buscar_original:
        orig_dict = ctx.buscar_original(f.ref_tipo, rs, rn)
    f.ref_fecha = original.fecha if original is not None else (orig_dict or {}).get('fecha', '')
    cuenta = original.cuenta_base if original is not None else (orig_dict or {}).get('cuenta_base', '')
    if cuenta and not f.base_manual:
        f.cuenta_base, f.origen, f.confianza = cuenta, 'referencia', 95
        f.explicacion = f'misma cuenta que {rs}-{rn}'
    if not f.ref_fecha:
        f.estado, f.motivo = 'revisar', f'Falta la fecha de {rs}-{rn} (no está en este lote ni en lotes anteriores)'
    elif f.estado == 'revisar' and f.motivo.startswith(('Nota sin documento', 'Falta la fecha')):
        f.estado, f.motivo = 'ok', ''


def se_puede_aprobar(f: Fila, ctx: Contexto) -> bool:
    """Filas en Revisar que se aprueban con un clic ("✅ Revisado"): solo las de confianza baja, cuya cuenta
    propuesta existe en el plan. Las demás (RUC inválido, NC sin referencia, cuenta inexistente, no cuadra…)
    necesitan corregir un dato antes de exportarse."""
    return f.estado == 'revisar' and f.motivo.startswith('Confianza baja') and bool(ctx.plan.get(f.cuenta_base))


def aplicar_cambio(f: Fila, ctx: Contexto, **cambios):
    """Edición desde la pantalla: actualiza la fila y recalcula lo que depende de ella."""
    if cambios.get('aceptar') and se_puede_aprobar(f, ctx):
        cambios['cuenta_base'] = f.cuenta_base          # aceptar la cuenta propuesta = elegirla a mano
    if 'cuenta_base' in cambios and (cambios['cuenta_base'] != f.cuenta_base
                                     or (f.estado == 'revisar' and f.motivo.startswith('Confianza baja'))):
        # elegir una cuenta (aunque sea la misma que se propuso) la confirma: antes, volver a elegir la
        # cuenta propuesta no hacía nada y la fila se quedaba en Revisar
        f.cuenta_base, f.base_manual, f.origen = cambios['cuenta_base'], True, 'editado'
        f.confianza = 100
        motivo_base = f.motivo.startswith(('Confianza', 'Sin cuenta de ventas', 'La cuenta')) and not f.motivo.startswith('La cuenta total')
        if f.estado == 'revisar' and ctx.plan.get(f.cuenta_base) and motivo_base:
            f.estado, f.motivo = 'ok', ''
        elif f.estado == 'ok' and not ctx.plan.get(f.cuenta_base):
            f.estado, f.motivo = 'revisar', f'La cuenta {f.cuenta_base or "(vacía)"} no existe en el plan'
    if 'condicion' in cambios and cambios['condicion'] in ('CON', 'CRE') and cambios['condicion'] != f.condicion:
        f.condicion = cambios['condicion']
        if not f.total_manual:
            f.cuenta_total = cuenta_total(f, ctx)
        f.glosa = glosa_de(f, ctx.cfg.glosa_detalle)
    if 'cuenta_total' in cambios and cambios['cuenta_total'] != f.cuenta_total:
        f.cuenta_total, f.total_manual = cambios['cuenta_total'], True
        if f.estado == 'ok' and not ctx.plan.get(f.cuenta_total):
            f.estado, f.motivo = 'revisar', f'La cuenta total {f.cuenta_total or "(vacía)"} no existe en el plan'
        elif f.estado == 'revisar' and f.motivo.startswith(('La cuenta total', 'Sin cuenta de caja')) and ctx.plan.get(f.cuenta_total):
            f.estado, f.motivo = 'ok', ''
    if 'es_anticipo' in cambios and bool(cambios['es_anticipo']) != f.es_anticipo and f.tipo in ('01', '03'):
        f.es_anticipo = bool(cambios['es_anticipo'])
        f.anticipo_marca = 'manual' if f.es_anticipo else ''
        if not f.base_manual and ctx.cfg.anticipo_pasivo:
            if f.es_anticipo:
                d = ctx.cuenta_de('ANTICIPO_RECIBIDO')
                f.cuenta_base = (d.hojas[0] if d.es_grupo else d.cuenta) if d else f.cuenta_base
                f.concepto = 'ANTICIPO_RECIBIDO'
            elif f.c is not None:
                from .clasificador_ventas import clasificar as _cl
                g = _cl(f.c, ctx, {}, {})
                f.cuenta_base, f.concepto = g.cuenta_base, g.concepto
        f.glosa = glosa_de(f, ctx.cfg.glosa_detalle)
    if 'doc_ref' in cambios and f.tipo in ('07', '08'):
        _cambiar_referencia(f, ctx, cambios['doc_ref'], cambios.get('original'))
    if 'centro_costos' in cambios:
        f.centro_costos = (cambios['centro_costos'] or '')[:9]
    if 'glosa' in cambios:
        f.glosa = (cambios['glosa'] or '')[:60]
    if 'confirmado' in cambios:
        f.confirmado = bool(cambios['confirmado'])
    if 'estado' in cambios and f.estado in ('hueco_anulado', 'faltante') and cambios['estado'] in ('hueco_anulado', 'faltante'):
        if cambios['estado'] == 'hueco_anulado' and f.estado == 'faltante':
            _fila_anulada(f, ctx, 'Marcado como anulado por el usuario', 'hueco_anulado')
        elif cambios['estado'] == 'faltante':
            f.estado, f.motivo, f.glosa = 'faltante', 'Marcado por el usuario: falta el XML', 'XML FALTANTE'
    if ('cuenta_base' in cambios or 'es_anticipo' in cambios) and 'centro_costos' not in cambios:
        f.centro_costos = centro_costos(f, ctx)
