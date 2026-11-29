"""Bitácora de seguridad: quién hizo qué y cuándo, para auditoría (ISO/IEC 27001, control 8.15 Registro).

Se guarda en la pestaña «Bitacora» de la hoja. El sistema solo agrega filas, nunca las cambia ni las borra.
No se registran contraseñas, frases secretas ni datos de los actores: solo el evento, el usuario y un detalle corto.
Si el registro falla (por ejemplo, Google no responde), la acción de la persona no se interrumpe.
"""
from __future__ import annotations

import socket

from .config import TAB_BITACORA
from .flujo import ahora

# Eventos que se registran (nombres fijos para poder filtrar y contar en una auditoría)
INGRESO = "Ingreso"
INGRESO_FALLIDO = "Ingreso fallido"
BLOQUEO = "Usuario bloqueado por intentos"
SESION_REANUDADA = "Sesión reanudada"
CIERRE = "Cierre de sesión"
CIERRE_INACTIVIDAD = "Cierre por inactividad"
CAMBIO_CLAVE = "Cambio de contraseña"
RECUPERACION_ADMIN = "Recuperación de administrador"
CONFIG_INICIAL = "Configuración inicial"
USUARIO_CREADO = "Usuario creado"
USUARIO_MODIFICADO = "Usuario modificado (roles o estado)"
CLAVE_RESTABLECIDA = "Contraseña restablecida"
CORREOS_BORRADOS = "Correos antiguos borrados"
CARGA_MASIVA = "Carga masiva"
DESCARGA = "Descarga de datos"
RESPALDO = "Respaldo descargado"
CONSULTA_BITACORA = "Consulta de la bitácora"

_SERVIDOR = socket.gethostname()[:40]


def registrar(store, usuario: str, evento: str, detalle: str = "", resultado: str = "OK") -> None:
    """Agrega una fila a la bitácora. Nunca interrumpe la acción si falla."""
    try:
        store.append(TAB_BITACORA, [{
            "fecha": ahora(), "usuario": str(usuario or "")[:60], "evento": evento,
            "detalle": str(detalle or "")[:300], "resultado": resultado, "servidor": _SERVIDOR,
        }])
    except Exception:  # noqa: BLE001
        pass
