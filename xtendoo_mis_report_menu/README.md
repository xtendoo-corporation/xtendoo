# Interactive MIS Reports

Interfaz interactiva de informes financieros para Odoo 19 Community, basada en
MIS Builder y las plantillas contables españolas de OCA.

## Compatibilidad

Este módulo funciona con **Odoo Community**. No depende de `account_reports`,
`web_enterprise` ni de ningún otro módulo Enterprise.

Dependencias directas:

- `mis_builder` de OCA/mis-builder.
- `l10n_es_mis_report` de OCA/l10n-spain.

Dependencias Community transitivas principales:

- `account` y `l10n_es` de Odoo Community.
- `report_xlsx` de OCA/reporting-engine.
- `date_range` de OCA/server-ux.

## Funcionalidad

- Selector unificado para los nueve informes contables españoles.
- Carga inicial inmediata sin ningún informe preseleccionado.
- Periodos mensuales, trimestrales, anuales, personalizados y de cierre.
- Comparación con el periodo anterior o el mismo periodo del año anterior.
- Diferencia absoluta y porcentual.
- Compañías tomadas del selector multiempresa global de Odoo.
- Selección de asientos publicados o todos los asientos desde Opciones.
- Selección opcional de diarios.
- Ocultación de filas sin importe.
- Opciones de PDF apaisado, descripción de columnas y modo ancho.
- Detalle de cuentas cargado bajo demanda.
- Drilldown a apuntes contables.
- Exportación PDF y XLSX mediante MIS Builder.
- Guardado como una instancia MIS estándar para responsables contables.
- Recuperación de instancias persistentes desde el menú Informes guardados.

La interfaz usa exclusivamente componentes y clases estándar de Odoo y
Bootstrap. El módulo no incluye CSS propio.

## Instalación

1. Añadir los repositorios OCA requeridos a la ruta de addons.
2. Actualizar la lista de aplicaciones.
3. Instalar `xtendoo_mis_report_menu`.

El acceso se encuentra en:

**Contabilidad > Informes > Informes financieros**

La pantalla muestra primero los parámetros disponibles. Después de configurar
el período y las opciones, seleccione un informe para iniciar automáticamente
el cálculo y seguir su estado en pantalla.

Los informes guardados se recuperan desde:

**Contabilidad > Informes > Informes guardados**

Los usuarios con acceso completo a contabilidad pueden consultar los informes.
Solo los responsables contables pueden guardar una exploración como instancia
MIS persistente.

## Licencia

AGPL-3.0 o posterior.
