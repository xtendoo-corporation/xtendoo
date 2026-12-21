## 19.0.2.15.0

- Puntos de extensión para skills de usuario (`xtd_ai_user_skill`): `xtd.ai.run`
  gana `allowed_tools` y `tool_call_limit` (solo reducen lo que ve y puede hacer el
  usuario en esa ejecución; las continuaciones tras una tarjeta los heredan),
  `_xtd_ai_start_run` acepta `skill` (gancho `_xtd_ai_apply_skill`) y la ruta
  `/xtd_ai/chat/send` y el servicio JS del chat aceptan `/comando`.
