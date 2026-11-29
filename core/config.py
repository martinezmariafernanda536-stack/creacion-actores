"""Constantes del sistema: columnas, estados, listas y reglas del flujo."""
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CATALOGOS_DIR = BASE_DIR / "data" / "catalogos"
PLANTILLA_BASE = BASE_DIR / "plantilla" / "plantilla_hermes_base.xlsx"

# ---------------------------------------------------------------------------
# Pestañas de la hoja de Google (o archivos CSV en modo local)
# ---------------------------------------------------------------------------
TAB_SOLICITUDES = "Solicitudes"
TAB_HISTORIAL = "Historial"
TAB_USUARIOS = "Usuarios"
TAB_NOTIFICACIONES = "Notificaciones"
TAB_ACTORES_CICLOPE = "Actores_CICLOPE"  # opcional: base de actores ya existentes
TAB_BORRADORES = "Borradores"  # lo que cada persona deja a medio llenar en Nueva solicitud
TAB_BITACORA = "Bitacora"  # registro de seguridad para auditoría (solo se agregan filas)
VERSION_SISTEMA = "v23 (2026-11)"

COLS_SOLICITUDES = [
    "radicado", "lote", "fecha_solicitud", "solicitante", "usuario_solicitante",
    # Validación previa: ¿ya existe en Hermes?
    "existe_en_hermes", "referencia_hermes_existente",
    "aplicativo", "estado",
    # Datos de la plantilla HERMES
    "tipo_organizacion", "tipo_entidad", "tipo_identificacion", "identificacion",
    "nombre_organizacion", "direccion", "continente", "pais", "departamento",
    "municipio", "email", "telefono_fijo", "telefono_movil",
    "fuente_dato", "observaciones_solicitante",
    # Gestión Hermes
    "responsable_hermes", "numero_itop", "codigo_hermes", "fecha_creado_hermes",
    # Gestión Cíclope
    "responsable_ciclope", "codigo_ciclope", "fecha_creado_ciclope",
    # Asignación de identificación por el GIT de TI (solo actores Designado)
    "responsable_ti", "fecha_id_ti",
    # Devoluciones
    "causal_devolucion",
    # Control
    "observaciones_revision", "fecha_actualizacion", "origen",
    # Correcciones posteriores al envío
    "correccion_estado", "correccion_detalle", "correccion_motivo", "correccion_fecha",
]
COLS_HISTORIAL = ["fecha", "radicado", "lote", "usuario", "accion",
                  "estado_anterior", "estado_nuevo", "observacion"]
COLS_USUARIOS = ["usuario", "nombre", "roles", "pin_hash", "activo",
                 "debe_cambiar", "intentos_fallidos", "bloqueado_hasta", "ultimo_ingreso"]
COLS_NOTIFICACIONES = ["id", "fecha", "usuario_destino", "nombre_destino", "tipo",
                       "radicado", "lote", "nombre_organizacion", "mensaje", "leido", "fecha_lectura"]
COLS_ACTORES_CICLOPE = ["nombre", "identificacion"]
COLS_BORRADORES = ["usuario", "fecha", "datos"]
COLS_BITACORA = ["fecha", "usuario", "evento", "detalle", "resultado", "servidor"]

TABS = {
    TAB_SOLICITUDES: COLS_SOLICITUDES,
    TAB_HISTORIAL: COLS_HISTORIAL,
    TAB_USUARIOS: COLS_USUARIOS,
    TAB_NOTIFICACIONES: COLS_NOTIFICACIONES,
    TAB_ACTORES_CICLOPE: COLS_ACTORES_CICLOPE,
    TAB_BORRADORES: COLS_BORRADORES,
    TAB_BITACORA: COLS_BITACORA,
}

# ---------------------------------------------------------------------------
# Roles
# ---------------------------------------------------------------------------
ROL_SOLICITANTE = "solicitante"
ROL_HERMES = "hermes"
ROL_CICLOPE = "ciclope"
ROL_ADMIN = "admin"
ROL_TI = "ti"
ROLES = [ROL_SOLICITANTE, ROL_HERMES, ROL_CICLOPE, ROL_TI, ROL_ADMIN]
ROLES_ETIQUETA = {
    ROL_SOLICITANTE: "Solicitante",
    ROL_HERMES: "Creación en Hermes",
    ROL_CICLOPE: "Creación en Cíclope",
    ROL_TI: "Designación APC (registro de Itop)",
    ROL_ADMIN: "Administrador",
}

# ---------------------------------------------------------------------------
# Estados del flujo
# ---------------------------------------------------------------------------
E_SOLICITADA = "Solicitud realizada"
E_PEND_DESIG = "Pendiente designación APC"  # Designado sin número: Designación APC registra el Itop
E_REVISION = "En revisión"
E_ITOP = "Itop en trámite"
E_DEVUELTA = "Devuelta para corrección"
E_PEND_CICLOPE = "Pendiente en Cíclope"
E_CREADO = "Creado"
E_ANULADA = "Anulada"

ESTADOS = [E_SOLICITADA, E_PEND_DESIG, E_REVISION, E_ITOP, E_DEVUELTA, E_PEND_CICLOPE, E_CREADO, E_ANULADA]
# Ruta Designado sin número: Designación APC registra el Itop (Pendiente designación APC → Itop en trámite),
# Cíclope asigna la identificación (Itop en trámite → Hermes), Hermes crea y Cíclope crea.
COLA_HERMES = [E_SOLICITADA, E_REVISION, E_ITOP]  # en Itop: solo los que no esperan identificación
COLA_CICLOPE = [E_PEND_CICLOPE, E_ITOP]  # en Itop: solo los Designado que esperan identificación
COLA_DESIGNACION = [E_PEND_DESIG]
ESTADOS_ABIERTOS = [E_SOLICITADA, E_PEND_DESIG, E_REVISION, E_ITOP, E_PEND_CICLOPE, E_DEVUELTA]

COLOR_ESTADO = {
    E_SOLICITADA: "#8a6d00",
    E_PEND_DESIG: "#9a4b12",
    E_REVISION: "#1f5fa8",
    E_ITOP: "#7a3fa0",
    E_DEVUELTA: "#b3261e",
    E_PEND_CICLOPE: "#0d7a6f",
    E_CREADO: "#2e7d32",
    E_ANULADA: "#5f6368",
}

# Colores pastel por estado: (fondo, texto). Se usan en filas de tablas y etiquetas.
PASTEL_ESTADO = {
    E_SOLICITADA: ("#FFF4CC", "#7A5B00"),     # amarillo suave
    E_PEND_DESIG: ("#FFE6D5", "#8A4210"),     # durazno
    E_REVISION: ("#DDEBFF", "#1F4E8C"),       # azul cielo
    E_ITOP: ("#EEE4FA", "#5B3A8A"),           # lila
    E_DEVUELTA: ("#FDE3E1", "#9B2C2C"),       # rosa
    E_PEND_CICLOPE: ("#D9F3EE", "#0F6B5F"),   # aguamarina
    E_CREADO: ("#DFF3E4", "#1E6B45"),         # verde menta
    E_ANULADA: ("#ECEEF1", "#4A5260"),        # gris perla
}

# ---------------------------------------------------------------------------
# Listas de la plantilla
# ---------------------------------------------------------------------------
APP_HERMES = "Hermes"
APP_CICLOPE = "Cíclope"
APP_AMBOS = "Hermes y Cíclope"
APLICATIVOS = [APP_HERMES, APP_CICLOPE, APP_AMBOS]

TO_COLOMBIANA = "Organización Colombiana"
TO_EXT_DOMICILIADA = "Extranjera domiciliada en Colombia"
TO_EXT_NO_DOMICILIADA = "Organización extranjera No domiciliada en Colombia"
TIPOS_ORGANIZACION = [TO_COLOMBIANA, TO_EXT_DOMICILIADA, TO_EXT_NO_DOMICILIADA]

TIPOS_ENTIDAD = ["Organización Pública/Gubernamental", "Organización Privada", "Organización Mixta"]

TI_NIT = "NIT"
TI_NIE = "NIE"
TI_NIF = "NIF"
TI_DESIGNADO = "Designado APC Colombia - GIT de TI"
TIPOS_IDENTIFICACION = [TI_NIT, TI_NIE, TI_NIF, TI_DESIGNADO]

PAIS_COLOMBIA = "COLOMBIA"
NO_APLICA = "No aplica"

# Regla institucional: Holanda y Reino Unido se reportan dentro de Unión Europea
CONTINENTE_FORZADO = {"HOLANDA": "Unión Europea", "REINO UNIDO": "Unión Europea"}

# Causales de devolución (además, siempre se puede escribir el detalle)
CAUSAL_OTRA = "Otro motivo"
CAUSALES_DEVOLUCION = [
    "El correo ya está asociado a otro actor",
    "El actor ya existe en el sistema de Hermes",
    "El actor ya existe en el sistema de Cíclope",
    "El actor no está creado en Hermes",
    CAUSAL_OTRA,
]

DIAS_ALERTA = 5  # días sin movimiento para marcar una solicitud como atrasada
