## 19.0.2.15.0

Ampliación de la lista de escritura (ola 1). La lista sigue siendo fija y la declara el
código de cada módulo `xtd_ai_tools_*`; las acciones sensibles siguen con tarjeta.

- Albaranes abiertos (`stock.picking`): fecha prevista, origen, nota y seguimiento.
- Reglas de reabastecimiento (`stock.warehouse.orderpoint`): crear y editar; mínimos,
  máximos, múltiplo y disparador siempre con tarjeta; las nuevas quedan en manual.
- Precios de proveedor (`product.supplierinfo`): precio, descuento y moneda con tarjeta.
- Eventos de calendario propios (`calendar.event`, módulo nuevo `xtd_ai_tools_calendar`):
  nunca envía correo; añadir asistentes o mover un evento con invitados, con tarjeta.
- Proyectos (`project.project`) y etiquetas (`crm.tag`, `project.tags`,
  `res.partner.category`): solo crear, sin renombrar ni borrar.
- Fechas con hora (`AAAA-MM-DD HH:MM`, zona horaria del usuario) en `create_record` y
  `update_record`; clase de política extra por campo o modelo (`op_class`); «Deshacer»
  dirigido por la spec (`undo_create`).
- Nueva pantalla de solo lectura Administración → Agente IA → «Qué puede escribir la IA».
