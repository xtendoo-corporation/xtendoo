Skills de usuario para el agente IA (`xtd_ai`): peticiones que el usuario repite y
guarda como `/comando` del chat, p. ej. `/lee-facturas`.

Una skill de usuario **no es una skill del sistema**: al ejecutarla, su texto se
convierte en el mensaje del usuario (con su autor y su versión). No entra en el prompt
de sistema ni en `load_skill`, y no da ninguna herramienta, permiso ni nivel nuevo:
la pasarela aplica los derechos, la tabla de política y las tarjetas de confirmación
de **quien la ejecuta**. La lista de herramientas de la skill solo puede *reducir* lo
que ya ve esa persona.

- Cualquier usuario del agente IA puede crear skills (ajuste «Los usuarios pueden
  crear skills»; por defecto activo).
- Compartirla con los demás la aprueba un **administrador de Agente IA**
  (`group_xtd_ai_manager`); puede aprobar las suyas. Si el autor cambia cualquier cosa
  (comando, título, descripción, texto, herramientas, áreas o tope de llamadas), vuelve
  a privada y hay que aprobarla otra vez.
- Se ejecuta solo por orden explícita (`/comando`), nunca desde `load_skill`.
- Límites: caracteres (4.000, tope 8.000), llamadas a herramientas por ejecución,
  ejecuciones al día por skill y usuario, y los límites de escritura de siempre.
