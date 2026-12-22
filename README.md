# Propuesta Contable de Ventas

Sube los **XML de ventas del mes** de una empresa → obtienes el **Excel listo para importar en NewContaSis**
(Utilitarios → Asistentes → Importación Registro de Ventas, 44 columnas A–AR), con la cuenta de ventas,
la cuenta del total, el tipo de cambio, los anulados y los anticipos ya resueltos.

App independiente de la de compras (otro repositorio, otra base de datos, otro personal).

```
XML / ZIP ─▶ lector UBL (corrige codificación) ─▶ ¿es de la empresa y del mes? ─▶ clasificación
         ─▶ cliente (03 sin DNI · código de anulado · clientes del exterior) ─▶ contado/crédito
         ─▶ concepto (mercadería / servicio / exportación / anticipo) ─▶ cuenta del plan de la empresa
         ─▶ huecos de correlativos → anulados · anticipos → Debe 1221 / Haber 70
         ─▶ Excel NewContaSis + Excel de revisión + reporte
```

## Cómo se usa

1. **Empresa** (barra lateral): buscarla escribiendo parte del nombre o del RUC, o crearla con RUC, razón social y,
   opcional, el rubro en texto libre ("compra y revende joyas").
2. **② Plan y conceptos** (una vez por empresa): subir el plan de cuentas exportado de NewContaSis, revisar
   el mapa de conceptos y **confirmarlo**. Si una cuenta tiene subcuentas (70321 → 7032101 asesoría,
   7032102 diseño web, 7032103 capacitaciones) la app elige la subcuenta por las palabras de los ítems.
3. **① Empresa → Entidades** (opcional): subir el Excel "CLIENTES - PROVEEDORES (TODOS)". De ahí salen el
   código de ANULADO (ej. `0000`) y el de BOLETA sin documento (`03`), y se reconocen los clientes del exterior.
4. **③ Tipo de cambio** (una vez al mes, sirve para todas las empresas): subir el PDF de SUNAT.
5. **④ Ventas del mes**: elegir el mes, subir los XML (sueltos o ZIP, también comunicaciones de baja y
   resúmenes diarios) y/o el **Excel de ventas del mes** → **GENERAR PROPUESTA** → revisar, corregir y **descargar**.
   Antes de los botones de descarga, el recuadro **Resumen de control** muestra lo que va al Excel: comprobantes
   por tipo (con las NC/ND y su referencia), contado/crédito, soles/dólares (US$ y TC), cuentas AD y AB, totales y
   estados, con alertas en amarillo. Los importes y totales cuentan solo lo que va al Excel; si hay comprobantes
   en Revisar de un tipo, condición o moneda, la cantidad lo indica en gris: "0 (+1 en Revisar)". Se recalcula con cada cambio; **Copiar resumen** lo deja en texto plano. El
   reporte de texto usa el mismo resumen (`motor/resumen.py`).

## Reglas principales

| Tema | Regla |
|---|---|
| Periodo | Solo entra lo emitido en el mes elegido; lo demás va a Excluidos, con un aviso en rojo que dice cuántos son y de qué mes (si ninguno es del mes elegido, pregunta si se eligió el mes equivocado). |
| Solo XML | Si se suben solo XML, sin el Excel de SUNAT, aviso en amarillo: la app no puede saber qué comprobantes se anularon después de emitidos (su XML conserva el monto). Subir siempre XML + Excel de SUNAT. |
| XML y Excel | Si el descargador no trae todos los XML (p. ej. las boletas), se sube también el Excel de ventas del mes (44 columnas A–AR, datos desde cualquier fila). El XML manda cuando existe (detalle para la glosa, forma de pago); del Excel solo entran los que no tienen XML. Nunca se duplican; si el total difiere, aviso. Filas del Excel con importes en cero → anulados. DNI `00000001` → boleta sin documento; DNI sin nombre → nombre de las entidades o "CLIENTE <DNI>". Facturas del Excel sin condición → la de las facturas con XML del mismo cliente. Filas del Excel sin ítems → la cuenta de ventas de las ventas con XML del mismo cliente o, si todas usan una sola, esa; si no se puede deducir quedan en Revisar con "Confianza baja" y se aprueban con un clic: la casilla **✅ Revisado** de cada fila, o el botón **✅ Marcar como revisadas las N filas con confianza baja** arriba de la tabla (o eligiendo la cuenta en AB, aunque sea la misma). Las filas que necesitan un dato (RUC, documento modificado, cuenta que no existe…) no se aprueban con la casilla: la app dice qué falta. Al marcar o corregir una fila, la pantalla se queda en la pestaña Revisar. Comprobantes en dólares del Excel (TC en Q, importes en soles) → se llevan a US$. Notas de crédito sin documento modificado en el Excel → se escribe en la columna "Doc. modificado" (p. ej. B003-7203). Filtro "Fuente" en la revisión. |
| Empresa | Si el RUC emisor no es la empresa, se excluye (es una compra u otra empresa). |
| Contado / crédito | De la forma de pago del XML. Cuenta total: contado soles **1011**, contado dólares **1012**, crédito **1212** (editable fila por fila y en bloque). Debe ser cuenta de digitar: en el Excel del plan de NewContaSis las de título van en negrita (10, 101) y las de digitar no, aunque tengan subcuentas (la 1011 de ESSENTTA tiene 1011001… y es de digitar). Una cuenta de título no se puede confirmar en el mapa. |
| Ventas al contado | Como AD ya es la caja, al importar marque **"Generar solo – Asientos de Venta"** en NewContaSis. |
| Boleta sin DNI | F = `0`, G = código de boleta de la empresa (`03`). Nunca `-`. Aviso si pasa de S/ 700. |
| Anulados | Importes en cero con la entidad de anulados que elija la empresa (opcional; si no se elige, `00000000000`). Huecos en la numeración → se proponen como anulados; se exportan solo los confirmados. Si el número es un anticipo referenciado en otro XML, es "XML faltante", no anulado. |
| Anticipos | El anticipo va a **1221**. La factura/boleta final se importa con su base neta y la app lista el asiento complementario **Debe 1221 / Haber 70** por cada anticipo aplicado. |
| Exportación | Cliente del exterior ya creado → su código; nuevo → 10000000001, 10000000002… (nunca se repite). |
| Detracción / percepción | Solo informativas en ventas: no se registran (AE–AJ, AO, AP vacíos). |
| Tipo de cambio | En todas las filas (soles y dólares), el del día de emisión o el inmediato anterior. |
| Moneda | NewContaSis lee I–P siempre en soles. Comprobantes en dólares: I–P convertidos con el TC, V = D, Q = TC y W = total en US$ (NewContaSis saca los dólares dividiendo entre Q). |
| Notas de crédito | Importes en positivo; el tipo 07 indica que es nota de crédito. R–U con el documento modificado. |
| Glosa | El texto del comprobante si cabe en 60 caracteres (varios ítems parecidos se combinan: "POR SERVICIO CONTABLE Y LABORAL MES SETIEMBRE"); si no, una glosa general. Se puede desactivar por empresa. |
| Centro de costos | Opcional por empresa (interruptor en ① Empresa): se sube el Excel de centros de costos y se elige el de servicios y el de mercaderías. Va en la columna Z; la AA queda vacía. |
| Cuentas | Siempre del plan de la empresa. Orden: regla de la empresa → memoria de correcciones → señales del XML → actividad/rubro → IA (opcional, solo entre cuentas reales). |

## Publicar en Streamlit Community Cloud

1. En https://share.streamlit.io → **Create app** → repositorio `jiguelin/propuesta-contable-ventas`, rama `main`, archivo `app.py`.
2. En **Advanced settings → Secrets** pegar (ver `.streamlit/secrets.toml.example`):
   ```toml
   APP_PASSWORD = "una-clave"            # muy recomendado: la dirección es pública
   ```
   Opcionales, solo cuando existan de verdad:
   ```toml
   DATABASE_URL = "postgresql+psycopg2://..."   # la dirección real de Supabase o Neon
   ANTHROPIC_API_KEY = "sk-ant-..."
   ```
3. Cada cambio que se sube al repositorio se publica solo.

> Sin `DATABASE_URL` la app usa una base SQLite temporal: en Streamlit Cloud **se borra al reiniciar**
> (planes, mapas, memoria y códigos de clientes del exterior).

### Base permanente con Neon

1. En https://console.neon.tech → **New project**: nombre `propuesta-contable-ventas`, Postgres 17 y región
   **AWS US West 2 (Oregon)**, la más cercana a los servidores de Streamlit Community Cloud.
2. En el proyecto → **Connect** → copiar la dirección (empieza con `postgresql://`).
3. En Streamlit Cloud → la app → **Settings → Secrets**, agregar una línea con esa dirección entre comillas:
   `DATABASE_URL = "postgresql://…"` y guardar. La app se reinicia sola.
4. La barra lateral debe decir **Base: Neon (permanente)**. Las tablas se crean solas la primera vez.

La dirección incluye la clave de la base: va solo en Secrets, nunca en el repositorio ni en mensajes.
Si la conexión falla, la app avisa en rojo, sigue con la base temporal y vuelve a intentar en la siguiente acción.
Pruebas contra Postgres: `TEST_PG_URL="postgresql+psycopg2://…" python -m pytest -q`.

## Línea de comandos

```bash
pip install -r requirements.txt
python cli.py --ruc 20000000101 --periodo 2026-09 --actividad comercial \
  --plan tests/datos/plan_prueba.xlsx --tc tests/datos/tipocambio_2026-09.pdf \
  --entidades tests/datos/entidades_prueba.xlsx --confirmar-anulados tests/datos/joyeria_set/*.xml
```

## Pruebas

```bash
python -m pytest -q
```

Los XML de `tests/datos/` son copias **anonimizadas** de comprobantes reales (clientes, emisores y cuentas
bancarias reemplazados por datos ficticios). **Este repositorio es público: no suba XML, planes ni entidades
reales de clientes.** Use la carpeta `privado/` (ignorada por git) para pruebas locales con datos reales.

## Estructura

```
app.py                       ← interfaz Streamlit (solo dibuja)
cli.py                       ← mismo motor por línea de comandos
motor/
  xml_parser.py              ← lector UBL 2.1 (copia de compras + codificación, anticipos, exportación)
  lector.py                  ← XML/ZIP, comunicaciones de baja (RA) y resúmenes diarios (RC); une XML + Excel
  excel_entrada.py           ← Excel de ventas del mes (cuando faltan XML)
  texto.py                   ← limpieza de nombres y glosas (copia de compras)
  tipo_cambio.py             ← PDF SUNAT (copia de compras + compra/venta)
  plan_cuentas.py            ← plan de NewContaSis, cuentas hoja por prefijo, giro
  entidades.py               ← Excel de entidades, códigos ANULADO/BOLETA, clientes del exterior
  conceptos.py               ← conceptos contables, mapa por empresa, subcuentas por palabras
  clasificador_ventas.py     ← cliente, condición, anticipo, exportación, NC/ND, cuentas, glosa
  correlativos.py            ← huecos en la numeración
  proceso.py                 ← orquesta un lote (sin base de datos) y aplica ediciones
  edicion.py                 ← cambios hechos en la tabla de la pantalla
  excel_ventas.py            ← Excel A–AR, Excel de revisión y reporte
  resumen.py                 ← resumen de control (recuadro, botón Copiar resumen y reporte)
  db.py                      ← base propia (Postgres o SQLite)
  servicio_ventas.py         ← une base de datos y motor
  ia.py                      ← Claude, opcional, solo entre cuentas del plan
tests/                       ← pytest con XML anonimizados y sintéticos
```

## A confirmar en la primera importación real en NewContaSis

- Comprobante en dólares: en el visor deben salir los importes en US$ de la factura (I–P van en soles; W en US$).
- ICBPER (impuesto a las bolsas de plástico, S/ 0.50 por bolsa) solo en AQ, sin sumarlo en O.
