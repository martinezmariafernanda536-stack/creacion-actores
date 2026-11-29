# Controles de seguridad del sistema Creación de Actores (v23)

Resumen técnico para auditoría (ISO/IEC 27001:2022 Anexo A). El detalle completo, con lo que corresponde a la entidad,
está en el documento «Cumplimiento ISO/IEC 27001 e ISO/IEC 42001».

| Control | Cómo lo cumple el sistema |
|---|---|
| 5.15 / 8.3 Control de acceso | Roles (solicitante, Hermes, Cíclope, TI, administrador); cada sección valida el rol, también si se abre su dirección directa. |
| 5.17 / 8.5 Autenticación | Contraseña de mínimo 10 caracteres con mayúscula, número y símbolo; cifrado PBKDF2-SHA256 con sal; bloqueo de 15 min tras 5 intentos; contraseña temporal de un solo uso; cierre por 30 min de inactividad. |
| 5.18 Derechos de acceso | El administrador crea, desactiva, cambia roles y restablece contraseñas; todo queda en la bitácora. |
| 5.34 Datos personales | No se guardan correos de los usuarios; el correo del actor es dato institucional. Aviso de uso en el ingreso. |
| 8.13 Respaldo | Página «Auditoría y respaldo»: copia completa de todas las pestañas (sin contraseñas). |
| 8.15 Registro | Pestaña «Bitacora»: ingresos, intentos fallidos, bloqueos, cierres, cambios de contraseña, gestión de usuarios, carga masiva, descargas y respaldos. El sistema solo agrega filas. Cada solicitud conserva además su «Historial». |
| 8.24 Criptografía | HTTPS de la plataforma; sesión del navegador firmada con HMAC; secretos fuera del código. |
| 8.28 Codificación segura | Validación de todos los campos; textos escapados en pantalla; protección contra inyección de fórmulas en Excel y CSV. |
| 8.4 / 8.32 Código y cambios | Versión visible en el menú; secretos excluidos por .gitignore. Se recomienda repositorio privado institucional y registro de cambios. |

**Inteligencia artificial (ISO/IEC 42001):** el sistema no usa inteligencia artificial. La detección de duplicados es una
comparación de texto determinística (rapidfuzz) y toda decisión la toma una persona. El código se desarrolló con
asistencia de un asistente de IA, revisado y probado por la responsable del sistema.
