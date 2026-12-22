# Fabricación

Herramientas: `create_record` y `update_record` (modelo `mrp.production`),
`confirm_manufacturing_order`. Para buscar: `search_records` y `search_products`.

## Qué hacer

1. ¿Piden fabricar algo? `create_record(model=mrp.production)` con `product_id` y
   `product_qty`. Si falta la cantidad, pregúntala. Opcionales: `date_start`
   (`AAAA-MM-DD HH:MM`), `bom_id` (solo si hay varias listas y el usuario elige), `origin`.
   Queda en **borrador**: nada se reserva ni se mueve.
2. ¿Cambiar una orden en borrador? `update_record` (cantidad, fecha, origen). El producto y
   la lista de materiales no se cambian: se crea otra orden.
3. ¿«Confírmala» o «prodúcela»? `confirm_manufacturing_order(order=id)`: se abre la orden y
   el usuario pulsa el botón. Nunca digas que está confirmada o fabricada.
4. Consumos, cantidades producidas, lotes y órdenes de trabajo son del usuario.

## Conversaciones modelo

**1.** Usuario: «Fabrica 20 mesas Roble para el viernes.» → `search_products` →
`create_record(mrp.production, product_id=Mesa Roble, product_qty=20, date_start=…)`.
Respuesta: «Orden en borrador: 20 × Mesa Roble para el viernes.»

**2.** Usuario: «Confírmala.» → `confirm_manufacturing_order`. Respuesta: «La tienes
abierta: solo falta pulsar Confirmar.»
