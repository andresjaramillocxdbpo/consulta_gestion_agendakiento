# Consulta de gestiones en agendamiento (API para el CRM hogar)

Servicio que recibe una cédula, busca sus escalamientos de cartera en moduloagenda
(**Cartera > Escalamiento::Consultar**, búsqueda por cédula) y responde si se puede crear la venta.
Incluye una interfaz web para administrarlo.

## Pantallas

| Pantalla | Para qué | Quién |
|---|---|---|
| **Panel** | Estado de cada usuario de agendamiento (sesión activa, último login, error), consultas de hoy, últimas consultas y alertas. Botón *Reconectar ahora*. | todos |
| **Consultas** | Registro de cada cédula consultada y lo respondido. Filtros y CSV. | todos |
| **Conexión** | URL, autenticación, campos, códigos HTTP y ejemplos (cURL, PHP, JS, Python) para el CRM. Probador de cédulas. | todos (probar: admin) |
| **Configuración** | Keepalive, reparto, regla (días a revisar, palabras clave en OBSERVACION), caché, retención, URL pública. | admin |
| **Notificaciones** | Correos con Para/CC/CCO y cuenta Outlook propia: venta no permitida, problemas de agendamiento y reporte programado. | admin |
| **Cédulas autorizadas** | Excepciones a la regla: cédulas que sí pueden crear la venta (motivo, vencimiento opcional, usos). | admin |
| **API keys** | Crear (se ve una sola vez), activar/desactivar, IPs permitidas, vencimiento, usos. | admin |
| **Usuarios** | Cuentas de moduloagenda (clave cifrada), correo del PIN, *Probar login*. | admin |
| **Correos** | De dónde se lee el PIN (IMAP o Outlook) y la cuenta Outlook que envía las alertas. | admin |

Login web con los usuarios de `app_usuarios` (los mismos de aut_agendamiento): `admin` administra; `operador`/`consulta` solo ven.

## Tablas (prefijo `cga_`, se crean solas al arrancar; también en `db/schema.sql`)

`cga_usuarios`, `cga_sesiones_correo`, `cga_config` (fila única), `cga_api_keys` (solo el sha256),
`cga_consultas` (log), `cga_alertas`, `cga_envios`, `cga_auditoria`, `cga_cedulas_autorizadas`, y `app_usuarios` (login web). En `aut_agendam`,
`app_usuarios` es la compartida con aut_agendamiento; en una base propia se crea vacía.

## Regla

1. Se miran los escalamientos de **N días o menos** (N configurable, 5 por defecto), contados desde
   **FECHA** (si viene vacía, FECHA INGRESO), en días de calendario. Sin fecha reconocible cuenta como reciente.
2. De cada uno reciente se abre el detalle y se lee **OBSERVACION**.
3. Si la observación contiene alguna de las **palabras clave** configurables (por defecto `CXD`, sin
   importar mayúsculas), ese escalamiento no bloquea. Si no la contiene, o no se pudo leer, **no se puede
   crear la venta**.
4. Sin escalamientos recientes, o todos con palabra clave → sí se puede.
5. **Cédulas autorizadas**: si la regla dice que no pero la cédula está en la lista (activa y sin vencer), sí
   se puede; la respuesta trae `autorizada_manualmente: true`, `autorizacion` y `motivo_regla`. Solo aplica si
   agendamiento se pudo consultar.

moduloagenda busca por coincidencia parcial (`999` trae `1999`): se deja solo la cédula exacta.

## Sesiones

- El servicio trabaja siempre (24/7): cada *keepalive_min* se verifica la sesión de cada usuario activo
  y se reabre sola (login + PIN) si cayó.
- **Agendamiento caído** (error de red, timeout o HTTP 5xx): se marca caído, se avisa por correo y se
  revisa cada 20 s hasta que vuelva. Mientras tanto la API responde `puede_crear_venta: false`,
  `validado: false` (no se crea la venta sin consultar). Un login que falla por esto no cuenta como
  credencial rechazada (no aplica la espera de 1–30 min).
- **Reparto**: todos los usuarios activos se mantienen abiertos y se usan. Cada consulta va al que tenga
  sesión abierta y menos consultas en curso. Límites en Configuración: *consultas por usuario* (2), *máximo
  de consultas a la vez* (10, total entre todos; tope = `HILOS_WEB` − 4) y *espera máxima en cola* (60 s).
  Si todo está lleno, la consulta espera turno; si se agota la espera responde `false`/503. Para más
  volumen: agregar usuarios en **Usuarios** (y subir el máximo si hace falta).
- Cookies en `instance/sesiones/<usuario>.pkl`: al reiniciar se reutiliza la sesión sin pedir PIN.
- Tras un login fallido el usuario espera 1, 5, 15 y 30 min antes de reintentar (para no bloquearlo).
- No usar a la misma hora un usuario que use otra app: se cierran la sesión mutuamente.

## Notificaciones (Outlook / Graph)

Cada una con su cuenta Outlook de **Correos** (con sesión iniciada), Para, CC y CCO, y un botón de prueba.

- **Venta no permitida**: cuando el CRM (origen API) consulta una cédula que no puede crear la venta. Trae
  cédula, nombre, motivo, fecha de habilitación y escalamientos recientes con su OBSERVACION. Una vez por
  cédula cada *notif_repetir_min*.
- **Problemas con agendamiento**: clave vencida o incorrecta (el usuario deja de usarse y no se reintenta
  hasta actualizar la clave en Usuarios, para no bloquear la cuenta), login fallido, agendamiento no responde,
  API sin sesiones, y recuperación. La misma alerta no se repite antes de *alerta_repetir_min*.
- **Reporte programado**: días y hora; periodo *hoy* (hasta la hora del envío) o *ayer*. Resumen + CSV
  adjunto. Si el servicio estaba apagado a esa hora, se envía al arrancar ese mismo día.

Historial en `cga_envios` (avisos y reportes) y `cga_alertas`.

## API

```
POST /api/validar   {"cedula": "1234567890", "detalle": false}
GET  /api/validar?cedula=1234567890&detalle=1
Header: X-API-Key: <llave>   (o Authorization: Bearer <llave>)
```

Respuesta 200: `puede_crear_venta`, `validado: true`, `motivo`, `fecha_habilitacion`, `dias_desde_ultimo`,
`fecha_ultimo_escalamiento`, `dias_minimos`, `total_escalamientos`, `escalamientos[]`, `consultado_en`,
`duracion_ms`, `usuario_agendamiento`, `desde_cache`. Errores: 400 cédula inválida, 401 llave,
502/503 agendamiento caído / sin sesión / error (con `puede_crear_venta: false`, `validado: false`: no crear
la venta, reintentar). Cualquier respuesta que no sea 200, o un timeout, = no crear la venta. Detalle en la
pantalla Conexión.
`GET /salud` sin llave.

## Instalación

```bash
python -m venv venv
venv\Scripts\pip install -r requirements.txt
```

En `instance/` (no va al repositorio): `config.json` con la conexión `base_agendam` (copiar
`config.example.json` y llenarlo); `secret.key` (se genera sola; cifra claves de usuarios y correos:
**si se pierde hay que volver a cargarlas**; al migrar de equipo con la misma base copiar `instance/` completa).

### Con una base de datos propia

1. Crear la base y sus tablas: `mysql -u <usuario> -p <base> < db/schema.sql` (o dejar que la app las
   cree al arrancar).
2. `instance/config.json` apuntando a esa base.
3. Arrancar y entrar a la web: con `app_usuarios` vacía pide crear el primer administrador.
4. En la web: **Correos** (de dónde se lee el PIN), **Usuarios** (cuentas de moduloagenda), **API keys**
   (llave para el CRM), **Configuración** (URL pública, alertas, regla).

```bash
venv\Scripts\python serve.py            # 0.0.0.0:8052, un solo proceso
venv\Scripts\python -m pytest -q tests
```

Logs: `instance/logs/app.log`.
