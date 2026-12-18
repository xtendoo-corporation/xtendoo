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
- Recarga automática al cambiar cualquier opción, sin perder el informe abierto.
- Navegación de periodo con flechas ◀ ▶ (mes, trimestre, ejercicio, fecha de cierre o
  rango personalizado).
- Comparación con N periodos anteriores o N años anteriores.
- Opciones recordadas durante la sesión del navegador (por compañías activas).
- Ocultar ceros, plegar/expandir ramas, búsqueda de líneas y orden por columna,
  todo en el navegador sin nuevas llamadas al servidor.
- Opciones de PDF apaisado y descripción de columnas.
- Detalle de cuentas cargado bajo demanda.
- Drilldown a apuntes contables.
- Exportación PDF y XLSX mediante MIS Builder.

La interfaz usa componentes y clases estándar de Odoo y Bootstrap, más una
pequeña hoja SCSS propia (`interactive_report.scss`) para el aspecto de informe
contable.

## Instalación

1. Añadir los repositorios OCA requeridos a la ruta de addons.
2. Actualizar la lista de aplicaciones.
3. Instalar `xtendoo_mis_report_menu`.

El acceso se encuentra en:

**Contabilidad > Informes > Informes financieros**

La pantalla muestra primero los parámetros disponibles. Después de configurar
el período y las opciones, seleccione un informe para iniciar automáticamente
el cálculo y seguir su estado en pantalla.

Los usuarios con acceso a contabilidad pueden consultar los informes. Las
exploraciones no se guardan: cada consulta usa una instancia MIS temporal.

## Licencia

AGPL-3.0 o posterior.
