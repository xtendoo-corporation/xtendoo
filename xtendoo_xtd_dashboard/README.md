# Xtendoo Xtd Dashboard

Pantalla de inicio por bloques para usuarios internos.

## Qué hace

- Bloques de sistema: tarjetas de ventas, presupuestos, compras y facturado, gráfico de ventas, estado de pedidos, actividades y productos más vendidos.
- Biblioteca de listas y kanban (facturas vencidas, entregas pendientes...) que se añaden desde «Editar dashboard».
- Diseño global (lo edita un administrador) o personal (preferencia «Dashboard personalizado Xtd»).

Cada bloque se muestra solo si su módulo está instalado y el usuario puede leer sus datos; ventas, compras y contabilidad no son dependencias.

## Cifras

- «Facturado» es el neto: facturas menos abonos, impuestos incluidos.
- La tendencia compara el periodo en curso con el anterior hasta el mismo día.

## Actualización desde el tema

Antes formaba parte de `xtendoo_xtd_theme`. Al actualizar el tema (`-u xtendoo_xtd_theme`) este módulo se instala solo y hereda bloques, diseños y preferencias.
