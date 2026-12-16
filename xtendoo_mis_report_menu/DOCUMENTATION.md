# Arquitectura de Interactive MIS Reports

## Motor de cálculo

El cálculo y el conocimiento contable pertenecen a los módulos Community de
OCA:

- MIS Builder evalúa KPI, periodos, comparaciones y drilldown.
- `l10n_es_mis_report` aporta las nueve plantillas españolas.
- Este módulo aporta el contrato interactivo y la acción cliente OWL.

No se reutiliza código ni se declara dependencia sobre Enterprise
`account_reports`.

## Flujo interactivo

1. El navegador solicita únicamente las opciones a `mis.report.interactive`.
2. El usuario configura los parámetros sin tener un informe preseleccionado.
3. Al seleccionar un informe, el navegador lanza el cálculo automáticamente.
4. El servicio crea una instancia MIS temporal propiedad del usuario.
5. El resumen se calcula con `no_auto_expand_accounts=True` mientras la
	interfaz muestra el estado de elaboración.
6. Las cuentas de un KPI se calculan únicamente al desplegar esa fila.
7. Las exploraciones no se guardan: la instancia temporal se reutiliza mientras
	se consulta el mismo informe.

Las respuestas obsoletas se descartan en el cliente mediante una secuencia de
peticiones. Las instancias temporales no pueden reutilizarse entre usuarios.
Las compañías se obtienen del contexto multiempresa activo de Odoo, sin
mantener una segunda selección dentro del informe.

Al reconstruir una comparación se eliminan primero las relaciones de suma y
las columnas derivadas. Así se respetan las restricciones de MIS Builder antes
de sustituir los períodos base.

## Compatibilidad Community verificada

La instalación y los tests se ejecutan también con una ruta de addons limitada
al núcleo Community y a estos repositorios:

- OCA/mis-builder.
- OCA/l10n-spain.
- OCA/reporting-engine.
- OCA/server-ux.
- Repositorio Xtendoo.

En ese entorno `account_reports` y `web_enterprise` no están disponibles en el
registro de módulos. La instalación, los tests Python y la acción OWL funcionan
sin ellos.
