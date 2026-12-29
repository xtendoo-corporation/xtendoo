# Xtendoo Xtd Theme

Identidad visual Xtd sobre Odoo 19 Community.

## Alcance

- Marca: login, registro, título, favicon, diálogos y gestor de bases de datos.
- Backend: colores, menú lateral de aplicaciones, panel de control, diálogos y calendario.
- Modo oscuro compilado con variables SCSS propias (también en el TPV).
- El dashboard de inicio está en `xtendoo_xtd_dashboard`.

## Dependencias

- `web`, `web_responsive`, `auth_signup`
- `disable_odoo_online`, `mail_debranding`, `portal_debranding`
- `xtendoo_xtd_dashboard`

`website_debranding` queda fuera para no instalar `website` de forma implícita.

## Colores

La paleta clara está en `static/src/scss/variables/xtd_palette.scss` y la oscura en `primary_variables.dark.scss`.
