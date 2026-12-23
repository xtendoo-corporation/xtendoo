## 19.0.2.20.0

- Las skills de usuario (`/comando`) forman parte de «Agente IA»: desaparece el módulo
  `xtd_ai_user_skill`. Al actualizar `xtd_ai` sus datos e identificadores pasan a
  `xtd_ai` sin desinstalarlo.
- Las extensiones `xtd_ai_tools_*` ya no aparecen en la pantalla de Aplicaciones.

## 19.0.2.17.0

Ampliación de la lista de escritura (ola 2), cada una en el puente de su módulo:

- Inventario: cantidad contada (`stock.quant`), siempre con tarjeta; aplicar el ajuste
  es siempre botón del usuario (`apply_inventory_count`).
- Ventas: reglas de tarifa (`product.pricelist.item`), siempre con tarjeta.
- Fabricación (`xtd_ai_tools_mrp`): órdenes en borrador; confirmar o producir es botón
  del usuario.
- Ausencias (`xtd_ai_tools_hr_leave`): solicitud propia por días, siempre con tarjeta.
- Soporte (`xtd_ai_tools_helpdesk`): crear y modificar tickets sin correos.
- Mantenimiento (`xtd_ai_tools_maintenance`): crear peticiones.

## 19.0.2.16.0

- «Sugerencia de mejora»: desde el menú del chat o bajo cada respuesta, el usuario
  propone una mejora a Xtendoo. Ve y edita todo lo que se envía (mensajes, documentos
  y datos técnicos), los nombres se cambian por códigos y da su consentimiento en cada
  envío. Se entrega activada; sin token no sale nada (queda pendiente). Se apaga en
  Ajustes y una actualización no la vuelve a encender. En Xtendoo la ven los usuarios
  internos. Contrato y datos personales:
  `docs/xtd_ai/CONTRATO_SUGERENCIAS.md`.
- Precios de Claude Sonnet 5.6 y Claude Opus 5.6 para el cálculo de coste.

## 19.0.2.15.0

- Puntos de extensión para skills de usuario (`xtd_ai_user_skill`): `xtd.ai.run`
  gana `allowed_tools` y `tool_call_limit` (solo reducen lo que ve y puede hacer el
  usuario en esa ejecución; las continuaciones tras una tarjeta los heredan),
  `_xtd_ai_start_run` acepta `skill` (gancho `_xtd_ai_apply_skill`) y la ruta
  `/xtd_ai/chat/send` y el servicio JS del chat aceptan `/comando`.

Ampliación de la lista de escritura (ola 1). La lista sigue siendo fija y la declara el
código de cada módulo `xtd_ai_tools_*`; las acciones sensibles siguen con tarjeta.

- Albaranes abiertos (`stock.picking`): fecha prevista, origen, nota y seguimiento.
- Reglas de reabastecimiento (`stock.warehouse.orderpoint`): crear y editar; mínimos,
  máximos, múltiplo y disparador siempre con tarjeta; las nuevas quedan en manual.
- Precios de proveedor (`product.supplierinfo`): precio, descuento y moneda con tarjeta.
- Eventos de calendario propios (`calendar.event`, módulo nuevo `xtd_ai_tools_calendar`):
  nunca envía correo; añadir asistentes o mover un evento con invitados, con tarjeta
  (rechazado si el calendario del usuario está sincronizado con Google u Outlook).
- Proyectos (`project.project`) y etiquetas (`crm.tag`, `project.tags`,
  `res.partner.category`): solo crear, sin renombrar ni borrar.
- Fechas con hora (`AAAA-MM-DD HH:MM`, zona horaria del usuario) en `create_record` y
  `update_record`; clase de política extra por campo o modelo (`op_class`); «Deshacer»
  dirigido por la spec (`undo_create`).
- Nueva pantalla de solo lectura Administración → Agente IA → «Qué puede escribir la IA».
