# Contrato `xtd.feedback/1`: sugerencias de mejora

Emisor: `xtd_ai` (cliente). Receptor: `xtd_feedback_server` (solo en xtendoo.es).
El código común está en `xtd_ai/tools/feedback_protocol.py` y el ejemplo que usan las
pruebas de los dos lados en `xtd_ai/tests/fixtures/feedback_v1.json`.

## Rutas

| Ruta | Qué hace | Bien |
|---|---|---|
| `GET /xtd_feedback/v1/ping` | Probar la conexión | 200 `{"ok": true}` |
| `POST /xtd_feedback/v1/suggestions` | JSON de la sugerencia | 201 nueva, 200 repetida: `{"ref": "SUG-0001"}` |
| `POST /xtd_feedback/v1/suggestions/<ref>/attachments/<sha256>` | Bytes de un documento anunciado en el JSON | 201 nuevo, 200 repetido |

## Cabeceras

- `Authorization: Bearer xtdfb_<8>_<secreto>`: un token por cliente. El receptor guarda
  solo su hash.
- `X-XTD-Timestamp`: segundos Unix; se admite un desfase de 300 s.
- `X-XTD-Signature`: HMAC-SHA256 en hexadecimal, con el token como clave, de
  `<timestamp>.<MÉTODO>.<ruta>.<sha256 del cuerpo>`.

La firma protege la integridad y limita la repetición de una petición capturada. No
protege si se roba el token, que viaja en la misma petición: por eso el emisor solo usa
https (salvo `localhost`) y no sigue redirecciones.

## Errores

Respuesta `{"error": "<código>"}`, sin explicar el motivo.

| Estado | Significado | Qué hace el emisor |
|---|---|---|
| 401 | Token, firma, hora o IP no válidos | Error |
| 409 | La misma petición llegó dos veces a la vez | Reintenta |
| 411 / 413 / 422 | Sin longitud, demasiado grande o no válida | Error |
| 429 | Máximo diario (`daily_limit`) o de espacio (`storage_limit`) del cliente | Espera un día y reintenta; no cuenta como intento |
| 5xx, sin conexión | Fallo temporal | Reintenta (1, 5, 30 y 120 min) |

## Reglas

- `idempotency_key` (UUID) identifica la sugerencia: repetir el mismo cuerpo devuelve la
  misma referencia; con otro cuerpo, 422.
- Límites: JSON 512 KB, 200 mensajes, sugerencia de 4.000 caracteres, 10 documentos,
  10 MB cada uno y 25 MB en total. Solo PDF, PNG, JPEG y WebP; el tipo se comprueba
  con los primeros bytes.
- El emisor guarda y envía exactamente el texto que el usuario vio y aceptó. La tabla
  de códigos (`[Contacto-1]` → nombre) no sale nunca de la base del cliente.
- Un cambio incompatible exige `xtd.feedback/2` y rutas `/v2/`; el receptor mantiene la
  versión anterior mientras haya clientes con ella.

## Datos personales

- Qué viaja: la sugerencia, los mensajes y documentos que el usuario deja marcados y los
  datos técnicos que ve en pantalla. Los nombres reconocidos del texto se cambian por
  códigos, salvo que el usuario elija mostrarlos; los documentos van completos.
- Quién lo ve: los usuarios internos de Xtendoo, nunca los de portal. Borrar los datos y
  gestionar los tokens es solo de los gestores.
- Encargado posterior: Anthropic, que recibe el JSON y los documentos para el análisis.
- Conservación en Xtendoo: conversación y documentos, 180 días tras cerrar la tarea y un
  año como máximo; «Borrar los datos del cliente» lo hace al momento. La sugerencia y el
  análisis se conservan en la tarea.
- La casilla del envío autoriza ese envío concreto. No sustituye al contrato de encargo de
  tratamiento con el cliente (art. 28 del RGPD).
