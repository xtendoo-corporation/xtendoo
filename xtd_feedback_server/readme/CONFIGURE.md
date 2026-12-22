1. Proyecto → Sugerencias IA → Clientes y tokens: crear el cliente y pulsar «Generar token». El token
   solo se ve una vez.
2. En la base del cliente, Ajustes → Agente IA → Sugerencias de mejora: pegarlo y
   pulsar «Probar conexión».
3. El análisis usa el proveedor y la clave de `xtd_ai` de esta base, con un tope de
   10 USD al mes. Necesita `queue_job` en marcha.

Cada cliente tiene un máximo de envíos al día (30, igual que el emisor) y de espacio guardado
(500 MB). Si en el disco del filestore quedan menos de 5 GB libres
(`xtd_feedback_server.min_free_gb`) se crea una actividad en el proyecto de sugerencias.

«Cambiar token» deja válido el anterior 7 días; «Anular tokens» los anula todos al momento.
