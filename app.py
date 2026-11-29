"""Sistema de solicitudes de creación de actores (terceros) en Hermes y Cíclope.

APC-Colombia · Dirección de Gestión de Demanda de Cooperación Internacional
"""
from __future__ import annotations

import hashlib
import html
import io
import zipfile
import json
import re
import secrets as _secrets_mod
from pathlib import Path
import time
import os
from datetime import datetime

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from unidecode import unidecode

st.set_page_config(page_title="Creación de actores | APC-Colombia", page_icon=":material/account_tree:", layout="wide")

from core import catalogos as cat  # noqa: E402
from core.auth import (  # noqa: E402
    MIN_LARGO, autenticar, borrar_correos_pendientes, cambiar_clave, datos_sesion, error_usuario, errores_clave,
    huella_de, normalizar_usuario, nuevo_usuario, recuperar_admin, restablecer_clave, usuarios_con_correo, verificar_clave,
)
from core.migracion import migrar_designados, migrar_sin_correos  # noqa: E402
from core.config import (
    CAUSAL_OTRA, CAUSALES_DEVOLUCION, E_PEND_DESIG,  # noqa: E402
    APP_AMBOS, APP_CICLOPE, APP_HERMES, COLA_CICLOPE, COLA_HERMES, PASTEL_ESTADO, DIAS_ALERTA,
    E_ANULADA, E_CREADO, E_DEVUELTA, E_ITOP, E_PEND_CICLOPE, E_SOLICITADA, ESTADOS,
    ESTADOS_ABIERTOS, NO_APLICA, PAIS_COLOMBIA, ROL_ADMIN, ROL_CICLOPE, ROL_HERMES, ROL_TI, ROLES,
    ROL_SOLICITANTE, ROLES_ETIQUETA, TAB_ACTORES_CICLOPE, TAB_BORRADORES, TAB_HISTORIAL, TAB_NOTIFICACIONES, TAB_SOLICITUDES,
    TAB_BITACORA, TAB_USUARIOS, TABS, TI_DESIGNADO, VERSION_SISTEMA,
    TI_NIT, TIPOS_ENTIDAD, TIPOS_IDENTIFICACION, TIPOS_ORGANIZACION, TO_COLOMBIANA,
    TO_EXT_DOMICILIADA,
)
from core.carga import CAMPOS_ACTUALIZABLES, cruzar_carga, tabla_cambios as cambios_de_carga  # noqa: E402
from core.correcciones import (  # noqa: E402
    C_PEND_CICLOPE, C_PEND_HERMES, CAMPOS, aplicar_correccion, leer_diff, rechazar_correccion,
    solicitar_correccion, usuarios_rol,
)
from core.exportar import df_seguro, generar_excel  # noqa: E402
from core import bitacora as bit  # noqa: E402
from core.historico import leer_historico  # noqa: E402
from core.flujo import (  # noqa: E402
    aplicar_accion, crear_solicitudes, dias_sin_movimiento, paso_actual, pasos_ruta,
    espera_designacion, reenviar_corregida,
)
from core.storage import crear_store, diagnosticar_conexion  # noqa: E402
from core import sesion as ses  # noqa: E402
from core.validaciones import (
    caracteres_no_validos, fuente_interna,  # noqa: E402
    buscar_duplicados, correo_en_uso, correo_valido, texto_libre, validar_nit, limpiar_texto, normalizar_identificacion,
    regla_tipo_identificacion, solo_digitos, validar_actor,
)
from core.config import PLANTILLA_BASE  # noqa: E402
from core.flujo import _hist, ahora  # noqa: E402

# ---------------------------------------------------------------------------
# Configuración y datos
# ---------------------------------------------------------------------------
ERROR_SECRETS = ""
try:
    # Se aceptan los nombres en mayúsculas o minúsculas (SHEET_ID o sheet_id)
    SECRETS = {str(k).lower(): st.secrets[k] for k in st.secrets}
    # Si se pegaron dentro de una sección, por ejemplo [general] o [secrets], se sacan de ahí
    for _sec in list(SECRETS.values()):
        if hasattr(_sec, "keys"):
            for _k in _sec.keys():
                if str(_k).lower() in ("sheet_id", "pin_salt", "gcp_json", "backend", "recuperar_admin"):
                    SECRETS.setdefault(str(_k).lower(), _sec[_k])
except Exception:  # noqa: BLE001  sin secrets.toml (Render) o texto de Secrets mal escrito
    SECRETS = {}
    for _ruta in (Path(".streamlit/secrets.toml"), Path.home() / ".streamlit" / "secrets.toml"):
        try:
            if _ruta.exists():
                import tomllib
                tomllib.loads(_ruta.read_text(encoding="utf-8"))
        except Exception as _e2:  # noqa: BLE001
            ERROR_SECRETS = str(_e2)
# En Render y similares los secretos llegan como variables de entorno (en MAYÚSCULAS)
for _clave in ("backend", "sheet_id", "pin_salt", "gcp_json", "local_folder", "recuperar_admin"):
    if _clave not in SECRETS and os.environ.get(_clave.upper()):
        SECRETS[_clave] = os.environ[_clave.upper()]
if "backend" not in SECRETS and ("gcp_json" in SECRETS or "gcp_service_account" in SECRETS):
    SECRETS["backend"] = "gsheets"
if SECRETS.get("backend") != "local" and SECRETS.get("backend") != "gsheets":
    # Nunca guardar en silencio dentro del servidor: sin llave de Google no se arranca.
    st.error("El sistema no está conectado a la hoja de Google, así que no se va a guardar nada.")
    if ERROR_SECRETS:
        st.warning("El texto de **Secrets** tiene un error de formato y no se pudo leer. Revisa comillas y "
                   "que el JSON esté entre las dos líneas de tres comillas simples ('''). Detalle: "
                   + ERROR_SECRETS[:400])
    elif SECRETS:
        st.caption("Nombres que sí se leyeron: " + ", ".join(sorted(SECRETS)))
    faltan = [n for n in ("SHEET_ID", "PIN_SALT", "GCP_JSON") if n.lower() not in SECRETS]
    st.markdown("Faltan estos valores en la configuración de la plataforma (Secrets o variables de entorno): "
                + ", ".join(f"**{n}**" for n in faltan) + ".")
    st.caption("En Streamlit Cloud van en Settings → Secrets, así: sheet_id = \"...\", pin_salt = \"...\" y "
               "gcp_json = ''' {...} '''. En Render van en Environment.")
    st.stop()
if SECRETS.get("backend") == "gsheets" and ("sheet_id" not in SECRETS or "pin_salt" not in SECRETS):
    st.error("Falta " + " y ".join(n for n in ("SHEET_ID", "PIN_SALT") if n.lower() not in SECRETS)
             + " en la configuración de la plataforma. Agrégalo y reinicia la app.")
    st.stop()
SAL = SECRETS.get("pin_salt", "cambiar-esta-sal")
MINUTOS_INACTIVIDAD = 30
# La recuperación de administrador está APAGADA por defecto y no aparece en pantalla.
# Solo se enciende si en la plataforma se crea la variable RECUPERAR_ADMIN con el valor SI.
# La recuperación de administrador no aparece para nadie. Solo se muestra si:
#   1) en la plataforma existe la variable RECUPERAR_ADMIN con un código secreto (mínimo 12 caracteres), y
#   2) se abre la app con el enlace privado  https://<tu-app>/?recuperar=<ese código>
CODIGO_RECUPERACION = str(SECRETS.get("recuperar_admin") or os.environ.get("RECUPERAR_ADMIN", "")).strip()


def recuperacion_activa() -> bool:
    if len(CODIGO_RECUPERACION) < 12:
        return False
    try:
        dado = str(st.query_params.get("recuperar", ""))
    except Exception:  # noqa: BLE001
        return False
    return _secrets_mod.compare_digest(dado, CODIGO_RECUPERACION)
EXPLICACION_ID = {
    "NIT": ("**NIT (Número de Identificación Tributaria):** es el número que asigna la DIAN en Colombia. Úsalo para "
            "organizaciones colombianas y extranjeras domiciliadas en Colombia. Son 10 dígitos: los 9 del número más "
            "el dígito de verificación, sin puntos, guiones ni caracteres especiales."),
    "NIE": ("**NIE (Número de Identificación Extranjero):** es el número de registro de la organización en su país "
            "de origen. Úsalo para organizaciones extranjeras **no domiciliadas** en Colombia. Puede tener letras y "
            "números; escríbelo sin puntos, guiones, espacios ni caracteres especiales."),
    "NIF": ("**NIF (Número de Identificación Fiscal):** es el número tributario de la organización en su país, "
            "como el NIF de España o Portugal. Úsalo para organizaciones extranjeras **no domiciliadas** en Colombia "
            "que se identifican con su número fiscal. Solo letras y números, sin puntos, guiones ni caracteres "
            "especiales."),
    "Designado APC Colombia - GIT de TI": (
            "**Designado APC Colombia – GIT de TI:** úsalo cuando la organización no tiene un número que se pueda "
            "registrar. Cíclope lo envía al GIT de TI con el código de Itop, TI asigna el número y luego se crea "
            "en Hermes (y en Cíclope, si aplica). "
            "Deja vacío el campo de identificación."),
}
AYUDA_CLAVE = (f"Mínimo {MIN_LARGO} caracteres, con al menos una mayúscula, una minúscula, un número y "
               "un carácter especial (por ejemplo ! @ # $ % & * ? -).")


@st.cache_resource(show_spinner=False)
def obtener_store():
    store = crear_store(SECRETS)
    store.ensure_tabs()  # crea las pestañas y columnas que falten
    migrar_sin_correos(store)  # borra correos que hayan quedado de versiones anteriores
    migrar_designados(store)  # Designado sin número: ahora los envía Cíclope a TI
    return store


try:
    store = obtener_store()
except Exception as e:  # noqa: BLE001
    st.error("No fue posible conectar con la hoja de Google.")
    if SECRETS.get("backend") == "gsheets":
        st.markdown("**Diagnóstico paso a paso.** El primer paso en rojo es el que hay que corregir:")
        try:
            for nombre, ok, detalle in diagnosticar_conexion(SECRETS):
                (st.success if ok else st.error)(f"**{nombre}:** {detalle}")
        except Exception as e2:  # noqa: BLE001
            st.warning(f"No se pudo completar el diagnóstico: {e2}")
        st.caption("Después de corregir algo en Google, recarga esta página. Si cambias una variable en Posit, "
                   "usa Republish para que la app la tome.")
    with st.expander("Detalle técnico del error"):
        st.code(f"{type(e).__name__}: {str(e)[:1500]}")
    st.stop()


@st.cache_data(ttl=180, show_spinner=False)  # se limpia sola al guardar; el botón "Actualizar datos" la refresca
def leer(tab: str) -> pd.DataFrame:
    return store.read(tab)


def refrescar():
    leer.clear()


st.markdown("""
<style>
[data-testid="stIconMaterial"] {font-family: 'Material Symbols Rounded' !important;}
.block-container {padding-top: 2.2rem; padding-bottom: 4rem; max-width: 1240px;}
h1, h2, h3, h4 {letter-spacing: -0.01em; color: #14284B;}
h1 {font-size: 1.75rem !important; font-weight: 600 !important;}
h3 {font-size: 1.12rem !important; font-weight: 600 !important;}
/* Encabezado de página */
.enc {border-left: 4px solid #1F4E8C; padding: 2px 0 2px 16px; margin-bottom: 1.4rem;}
.enc h1 {margin: 0; padding: 0;}
.enc p {margin: 4px 0 0 0; color: #5A6473; font-size: .95rem; max-width: 72ch;}
/* Pasos del formulario (secuencia real) */
.paso-t {display:flex; align-items:center; gap:10px; margin: 1.6rem 0 .6rem 0;}
.paso-t .n {width:26px; height:26px; border-radius:50%; background:#14284B; color:#fff; font-weight:600;
            font-size:.82rem; display:flex; align-items:center; justify-content:center; flex:none;}
.paso-t .t {font-weight:600; font-size:1.05rem; color:#14284B;}
.paso-t .d {color:#5A6473; font-size:.88rem;}
/* Indicadores */
[data-testid="stMetric"] {background:#FFFFFF; border:1px solid #DCE1E8; border-radius:6px; padding:12px 16px;}
[data-testid="stMetricLabel"] p {color:#5A6473; font-size:.85rem;}
[data-testid="stMetricValue"] {color:#14284B; font-weight:600; font-variant-numeric: tabular-nums;}
/* Estado */
.badge {display:inline-block; padding:2px 10px; border-radius:4px; font-size:.78rem; font-weight:600;
        vertical-align: middle; border:1px solid currentColor;}
/* Línea de tiempo */
.tl {display:flex; gap:0; align-items:center; flex-wrap:wrap; margin:.5rem 0 1rem 0;}
.tl .paso {display:flex; align-items:center; gap:8px; font-size:.86rem; color:#5A6473;}
.tl .punto {width:22px; height:22px; border-radius:50%; border:2px solid #C3CAD4; display:flex;
            align-items:center; justify-content:center; font-size:.72rem; font-weight:600; background:#fff;}
.tl .hecho .punto {background:#1E6B45; border-color:#1E6B45; color:#fff;}
.tl .actual .punto {border-color:#1F4E8C; color:#1F4E8C;}
.tl .hecho {color:#1E6B45;} .tl .actual {color:#1F4E8C; font-weight:600;}
.tl .linea {width:40px; height:2px; background:#C3CAD4; margin:0 8px;}
.tl .linea.hecho {background:#1E6B45;}
/* Ingreso */
.ingreso-inst {color:#5A6473; font-size:.88rem; margin-bottom: 1.6rem; line-height:1.45;}
.ingreso-tit {font-size:1.6rem; font-weight:600; color:#14284B; line-height:1.25; margin:0 0 .5rem 0;}
.ingreso-desc {color:#3A4554; font-size:.95rem; line-height:1.55; margin-bottom:1.2rem;}
/* Barra lateral */
.usuario-bloque {padding: 4px 0 8px 0;}
.usuario-bloque .nom {font-weight:600; font-size:.95rem;}
.usuario-bloque .cor, .usuario-bloque .rol {font-size:.8rem; opacity:.8;}
[data-testid="stSidebarNav"] a span {font-size: .93rem;}
/* Se ocultan el menú y el botón de publicar de Streamlit, pero NO el botón que abre el menú lateral */
header [data-testid="stMainMenu"], header [data-testid="stAppDeployButton"], header [data-testid="stToolbarActions"] {display:none;}
[data-testid="stExpandSidebarButton"] {display:inline-flex !important;}
/* Marcos invisibles que guardan la sesión en el navegador */
.element-container:has(iframe[height="0"]), [data-testid="stElementContainer"]:has(iframe[height="0"]) {display:none;}
/* Colores institucionales también aquí, por si el archivo .streamlit/config.toml no se carga */
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&display=swap');
.stApp, .stApp p, .stApp label, .stApp li, .stApp input, .stApp textarea, .stApp h1, .stApp h2, .stApp h3, .stApp h4,
.stApp button p, [data-testid="stSidebarNav"] span:not([data-testid="stIconMaterial"]) {font-family: 'IBM Plex Sans', sans-serif;}
[data-testid="stIconMaterial"] {font-family: 'Material Symbols Rounded' !important;}
.stApp button[kind="primary"], .stApp button[kind="primaryFormSubmit"],
.stApp [data-testid="stBaseButton-primary"], .stApp [data-testid="stBaseButton-primaryFormSubmit"] {
    background-color: #1F4E8C !important; border-color: #1F4E8C !important; color: #FFFFFF !important;}
.stApp button[kind="primary"]:hover, .stApp button[kind="primaryFormSubmit"]:hover,
.stApp [data-testid="stBaseButton-primary"]:hover, .stApp [data-testid="stBaseButton-primaryFormSubmit"]:hover {
    background-color: #14284B !important; border-color: #14284B !important;}
[data-testid="stSidebar"] {background-color: #14284B !important;}
[data-testid="stSidebar"] * {color: #E8EDF5;}
[data-testid="stSidebar"] [data-testid="stSidebarNavLink"][aria-current="page"],
[data-testid="stSidebar"] a[aria-current="page"] {background-color: #1E3863 !important;}
[data-testid="stSidebar"] button {background-color: transparent !important; border-color: #2C4673 !important;}
[data-testid="stSidebar"] hr {border-color: #2C4673 !important;}
[data-testid="stSidebar"] input {background-color: #1E3863 !important; color: #E8EDF5 !important;}
</style>
""", unsafe_allow_html=True)


def encabezado(titulo: str, descripcion: str = ""):
    d = f"<p>{html.escape(descripcion)}</p>" if descripcion else ""
    st.markdown(f"<div class='enc'><h1>{html.escape(titulo)}</h1>{d}</div>", unsafe_allow_html=True)


def paso(n: int, titulo: str, descripcion: str = ""):
    d = f"<span class='d'>{html.escape(descripcion)}</span>" if descripcion else ""
    st.markdown(f"<div class='paso-t'><span class='n'>{n}</span><span class='t'>{html.escape(titulo)}</span>{d}</div>",
                unsafe_allow_html=True)


ETIQUETAS = {
    "numero_itop": "Número de Itop", "responsable_ti": "Asignó la identificación (Cíclope)", "fecha_id_ti": "Fecha de asignación",
    "fecha_creado_hermes": "Creado en Hermes", "fecha_creado_ciclope": "Creado en Cíclope",
    "radicado": "Radicado", "lote": "Lote", "nombre_organizacion": "Organización",
    "tipo_identificacion": "Tipo de identificación", "identificacion": "Identificación", "pais": "País",
    "municipio": "Municipio / ciudad", "aplicativo": "Crear en", "estado": "Estado", "solicitante": "Solicitante",
    "fecha_solicitud": "Fecha de solicitud", "fecha_actualizacion": "Última actualización",
    "dias": st.column_config.NumberColumn("Días sin movimiento", format="%d"),
    "fuente": "Fuente", "nombre": "Nombre", "coincidencia": "Coincidencia",
    "puntaje": st.column_config.ProgressColumn("Similitud", min_value=0, max_value=100, format="%d"),
    "fecha": "Fecha", "usuario": "Usuario", "accion": "Acción", "estado_nuevo": "Estado resultante",
    "observacion": "Observación", "usuario": "Usuario", "roles": "Roles", "activo": "Activo",
}


def _pintar_fila(fila):
    bg, fg = PASTEL_ESTADO.get(fila.get("estado"), ("", ""))
    estilo = f"background-color: {bg};" if bg else ""
    return [estilo + (f" color: {fg}; font-weight: 600;" if c == "estado" and fg else "") for c in fila.index]


def tabla(df, **kw):
    fechas = [c for c in df.columns if str(c).startswith("fecha")]
    if fechas:  # se muestran sin segundos (solo cambia cómo se ven, no los datos)
        df = df.copy()
        for c in fechas:
            df[c] = df[c].astype(str).str.slice(0, 16)
    cfg = {c: ETIQUETAS[c] for c in df.columns if c in ETIQUETAS}
    cfg.update(kw.pop("column_config", {}))
    datos = df.style.apply(_pintar_fila, axis=1) if "estado" in df.columns and len(df) <= 3000 else df
    return st.dataframe(datos, hide_index=True, use_container_width=True, column_config=cfg, **kw)


def clave_tabla(base: str, v: pd.DataFrame) -> str:
    """Clave de una tabla seleccionable que cambia cuando cambian sus filas.

    Así, si una solicitud sale de la lista (por ejemplo, al pasarla de Hermes a Cíclope), la selección anterior
    se borra en lugar de apuntar a una fila que ya no existe o, peor, a otro actor.
    """
    huella = hashlib.md5("|".join(map(str, v.get("radicado", pd.Series(dtype=str)))).encode()).hexdigest()[:10]
    return f"{base}_{huella}"


def filas_elegidas(ev, v: pd.DataFrame) -> list[int]:
    return [i for i in (ev.selection.rows if ev is not None else []) if 0 <= i < len(v)]


def filtro_estados(df: pd.DataFrame, estados: list[str], key: str) -> list[str]:
    """Botones de estado con su número: un clic filtra la tabla; varios se pueden combinar."""
    cuenta = df["estado"].value_counts()
    presentes = [e for e in estados if cuenta.get(e, 0)]
    if len(presentes) <= 1:
        return []
    return st.pills("Filtrar por estado", presentes, selection_mode="multi", key=key,
                    format_func=lambda e: f"{e} ({int(cuenta.get(e, 0))})") or []


def leyenda_estados():
    chips = "".join(
        f"<span style='display:inline-block;margin:0 6px 6px 0;padding:2px 10px;border-radius:999px;"
        f"background:{bg};color:{fg};font-size:.78rem;font-weight:600'>{html.escape(e)}</span>"
        for e, (bg, fg) in PASTEL_ESTADO.items())
    st.markdown(f"<div style='margin:.2rem 0 .6rem 0'>{chips}</div>", unsafe_allow_html=True)


def badge(estado: str) -> str:
    bg, fg = PASTEL_ESTADO.get(estado, ("#ECEEF1", "#4A5260"))
    return (f"<span class='badge' style='color:{fg}; background:{bg}; border-color:{bg}'>"
            f"{html.escape(estado)}</span>")


def linea_tiempo(row: dict) -> str:
    pasos = pasos_ruta(row.get("aplicativo") or APP_AMBOS, row.get("tipo_identificacion") == TI_DESIGNADO)
    est = row.get("estado")
    if est in (E_ANULADA,):
        return f"<div class='tl'>{badge(est)}</div>"
    hecho = paso_actual(row)
    partes = []
    for i, p in enumerate(pasos):
        if est == E_CREADO or i <= hecho:
            cls, simb = "hecho", "✓"
        elif i == hecho + 1 and est != E_DEVUELTA:
            cls, simb = "actual", str(i + 1)
        else:
            cls, simb = "", str(i + 1)
        if i:
            partes.append(f"<div class='linea {'hecho' if cls == 'hecho' else ''}'></div>")
        partes.append(f"<div class='paso {cls}'><div class='punto'>{simb}</div>{p}</div>")
    if est == E_DEVUELTA:
        partes.append(f"<div style='margin-left:12px'>{badge(est)}</div>")
    return f"<div class='tl'>{''.join(partes)}</div>"


def filtrar_texto(df: pd.DataFrame, texto: str, cols=("nombre_organizacion", "identificacion", "lote", "radicado")) -> pd.DataFrame:
    """Búsqueda sin distinguir mayúsculas ni tildes."""
    if not texto or df.empty:
        return df
    t = unidecode(texto).lower().strip()
    base = df[list(cols)].astype(str).agg(" ".join, axis=1).map(lambda x: unidecode(x).lower())
    return df[base.str.contains(t, regex=False)]


def fila(df: pd.DataFrame, radicado: str) -> dict:
    return df[df["radicado"] == radicado].iloc[0].to_dict()


def ficha_actor(r: dict):
    st.markdown(f"<h3 style='margin:0 0 .2rem 0'>{html.escape(r['nombre_organizacion'])} &nbsp;{badge(r['estado'])}</h3>", unsafe_allow_html=True)
    st.markdown(linea_tiempo(r), unsafe_allow_html=True)
    if r.get("correccion_estado"):
        st.warning(f"Corrección {r['correccion_estado'].lower()}: {r.get('correccion_motivo') or ''}")
    c1, c2, c3 = st.columns(3)
    c1.markdown(f"**Radicado:** {r['radicado']}  \n**Lote:** {r['lote']}  \n**Solicitante:** {r['solicitante']}  \n"
                f"**Fecha:** {r['fecha_solicitud'][:16]}")
    c2.markdown(f"**{r['tipo_identificacion']}:** {r['identificacion'] or '— (por asignar)'}  \n"
                f"**Tipo:** {r['tipo_organizacion']}  \n**Entidad:** {r['tipo_entidad']}  \n"
                f"**Aplicativo:** {r['aplicativo']}  \n**¿Existía en Hermes?:** {r.get('existe_en_hermes') or '—'}"
                + (f" ({r['referencia_hermes_existente']})" if r.get("referencia_hermes_existente") else ""))
    lugar = ", ".join(x for x in (r["municipio"], r["departamento"] if r["departamento"] != NO_APLICA else "",
                                  r["pais"].title() if r["pais"] else "", r["continente"]) if x) or "Sin registrar"
    c3.markdown(f"**Ubicación:** {lugar}  \n"
                f"**Dirección:** {r['direccion']}  \n**Correo:** {r['email']}  \n"
                f"**Teléfonos:** {r['telefono_fijo'] or '—'} / {r['telefono_movil'] or '—'}")
    extras = []
    if r.get("fuente_dato"):
        extras.append(f"**Fuente del dato:** {r['fuente_dato']}")
    if r.get("observaciones_solicitante"):
        extras.append(f"**Observaciones del solicitante:** {r['observaciones_solicitante']}")
    if r.get("numero_itop"):
        extras.append(f"**Itop:** {r['numero_itop']}")
    if r.get("codigo_hermes"):
        extras.append(f"**Código Hermes:** {r['codigo_hermes']}")
    if r.get("codigo_ciclope"):
        extras.append(f"**Código Cíclope:** {r['codigo_ciclope']}")
    if r.get("observaciones_revision"):
        extras.append(f"**Observaciones de revisión:** {r['observaciones_revision']}")
    if extras:
        st.markdown("  \n".join(extras))


def historial_de(radicado: str):
    h = leer(TAB_HISTORIAL)
    h = h[h["radicado"] == radicado].sort_values("fecha", ascending=False)
    if h.empty:
        st.caption("Sin movimientos registrados en el sistema.")
    else:
        tabla(h[["fecha", "usuario", "accion", "estado_nuevo", "observacion"]])


def mostrar_duplicados(nombre, tipo_id, ident, excluir=""):
    dup = buscar_duplicados(nombre, tipo_id, ident, leer(TAB_SOLICITUDES), leer(TAB_ACTORES_CICLOPE),
                            excluir_radicado=excluir)
    if dup.empty:
        return dup
    exactos = dup[dup["coincidencia"] == "Misma identificación"]
    if not exactos.empty:
        st.error("Ya existe un actor con esta misma identificación.")
    elif (dup["coincidencia"] == "Mismo nombre").any():
        st.warning("Ya hay una organización con el mismo nombre (aunque cambien tildes, mayúsculas, puntos o "
                   "terminaciones como S.A.S. o Ltda.). Revisa que no sea la misma antes de continuar.")
    else:
        st.warning("Hay organizaciones con nombre parecido. Revisa que no sea la misma.")
    tabla(dup)
    return dup


# ---------------------------------------------------------------------------
# Acceso
# ---------------------------------------------------------------------------
def pantalla_login():
    _, centro, _ = st.columns([1, 1.5, 1])
    with centro:
        st.markdown("<div style='height:6vh'></div>", unsafe_allow_html=True)
        st.markdown("<div class='ingreso-inst'>Agencia Presidencial de Cooperación Internacional de Colombia<br>"
                    "Dirección de Gestión de Demanda de Cooperación Internacional</div>"
                    "<div class='ingreso-tit'>Solicitudes de creación de actores</div>"
                    "<div class='ingreso-desc'>Registra organizaciones para su creación en Hermes y Cíclope "
                    "y consulta en qué fase va cada solicitud.</div>", unsafe_allow_html=True)
        with st.form("login"):
            usuario_in = st.text_input("Usuario", placeholder="Por ejemplo: ngomez")
            clave = st.text_input("Contraseña", type="password")
            ok = st.form_submit_button("Ingresar", type="primary", use_container_width=True)
        if ok:
            # Se lee la hoja sin caché para que el bloqueo por intentos sea exacto
            u, mensaje = autenticar(store, store.read(TAB_USUARIOS), usuario_in, clave, SAL)
            if u:
                bit.registrar(store, u["usuario"], bit.INGRESO)
                st.session_state.usuario = u
                st.session_state.ultima_actividad = time.time()
                st.session_state.pop("sin_reanudar", None)
                st.session_state.ficha_ts = 0  # la ficha del navegador se guarda en la siguiente carga
                refrescar()
                st.rerun()
            quien = normalizar_usuario(usuario_in)
            if "bloqueado" in mensaje:
                bit.registrar(store, quien, bit.BLOQUEO, mensaje.split(".")[0], "Rechazado")
            else:
                bit.registrar(store, quien, bit.INGRESO_FALLIDO, "Usuario o contraseña no válidos", "Rechazado")
            st.error(mensaje)
        st.caption("Si no tienes usuario o olvidaste tu contraseña, pídelo al administrador del sistema.")
        st.caption(":material/shield: Sistema de uso exclusivo para personal autorizado de APC-Colombia. Los ingresos "
                   "y las acciones quedan registrados para control y auditoría. Los datos se tratan según la política "
                   "de tratamiento de datos personales de la entidad (Ley 1581 de 2012).")
        if recuperacion_activa():
          with st.expander("Recuperación de administrador"):
            st.caption("Solo tú ves esta opción porque entraste con el enlace privado. Necesitas la frase secreta del "
                       "sistema (PIN_SALT). Cuando recuperes el acceso, borra la variable RECUPERAR_ADMIN.")
            with st.form("recuperar"):
                r_usuario = st.text_input("Tu usuario de administrador")
                r_frase = st.text_input("Frase secreta", type="password")
                r1 = st.text_input("Nueva contraseña", type="password", help=AYUDA_CLAVE)
                r2 = st.text_input("Repite la nueva contraseña", type="password")
                if st.form_submit_button("Cambiar contraseña"):
                    intentos_r = st.session_state.get("intentos_recuperar", 0)
                    if intentos_r >= 3:
                        st.error("Superaste los 3 intentos. Recarga la página para intentar de nuevo.")
                    elif not _secrets_mod.compare_digest(r_frase.strip(), SAL.strip()):
                        st.session_state.intentos_recuperar = intentos_r + 1
                        bit.registrar(store, normalizar_usuario(r_usuario), bit.RECUPERACION_ADMIN,
                                      "Frase secreta incorrecta", "Rechazado")
                        st.error("La frase secreta no es correcta.")
                    else:
                        err = errores_clave(r1, r_usuario)
                        if r1 != r2:
                            err.append("Las dos contraseñas no coinciden.")
                        if not err:
                            e = recuperar_admin(store, store.read(TAB_USUARIOS), r_usuario, r1, SAL)
                            if e:
                                err.append(e)
                        if err:
                            st.error("\n".join(f"- {x}" for x in err))
                        else:
                            bit.registrar(store, normalizar_usuario(r_usuario), bit.RECUPERACION_ADMIN,
                                          "Contraseña de administrador cambiada con la frase secreta")
                            refrescar()
                            st.success("Contraseña cambiada. Ya puedes ingresar con tu usuario y la nueva contraseña.")


def pantalla_configuracion_inicial():
    """Solo aparece mientras no exista ningún usuario: crea el administrador y carga el histórico."""
    _, centro, _ = st.columns([1, 1.8, 1])
    with centro:
        st.markdown("<div style='height:4vh'></div>", unsafe_allow_html=True)
        encabezado("Configuración inicial",
                   "Esta pantalla aparece una sola vez. Crea tu usuario de administrador y, si quieres, "
                   "carga los actores de la plantilla de Excel actual.")
        hoja = getattr(store, "sh", None)
        if hoja is not None:
            st.info(f"Conectado a la hoja de Google **{hoja.title}** (ID que termina en …{hoja.id[-6:]}). "
                    f"[Abrir esa hoja](https://docs.google.com/spreadsheets/d/{hoja.id}). "
                    "Si no es la hoja que esperas, corrige SHEET_ID antes de continuar.")
        with st.form("instalacion"):
            frase = st.text_input("Frase secreta", type="password",
                                  help="La misma que escribiste en pin_salt dentro de los Secrets. "
                                       "Así se comprueba que quien configura es quien instaló la app.")
            c1, c2 = st.columns(2)
            nombre = c1.text_input("Tu nombre", help="Escríbelo igual que en la plantilla, por ejemplo Natalia Gomez.")
            usuario_in = c2.text_input("Elige tu nombre de usuario", placeholder="Por ejemplo: ngomez",
                                   help="Con él vas a ingresar. Letras minúsculas, números, punto o guion, sin espacios.")
            c1, c2 = st.columns(2)
            pin1 = c1.text_input("Crea tu contraseña", type="password", help=AYUDA_CLAVE)
            pin2 = c2.text_input("Repite la contraseña", type="password")
            st.caption("La contraseña debe tener: " + AYUDA_CLAVE)
            archivo = st.file_uploader("Plantilla de Excel con los actores actuales (opcional)", type=["xlsx"])
            enviar = st.form_submit_button("Terminar configuración", type="primary")
        if enviar:
            errores = []
            if frase.strip() != SAL.strip():
                errores.append("La frase secreta no coincide con la variable PIN_SALT de la plataforma. "
                               "Revisa mayúsculas, tildes y espacios: debe ser idéntica.")
            if not limpiar_texto(nombre):
                errores.append("Escribe tu nombre.")
            if error_usuario(usuario_in):
                errores.append(error_usuario(usuario_in))
            errores += errores_clave(pin1, usuario_in)
            if pin1 != pin2:
                errores.append("Las dos contraseñas no coinciden.")
            if errores:
                st.error("\n".join(f"- {e}" for e in errores))
                return
            with st.spinner("Configurando… puede tardar un minuto si cargas la plantilla."):
                n = 0
                if archivo is not None and leer(TAB_SOLICITUDES).empty:
                    filas = leer_historico(archivo)
                    store.append(TAB_SOLICITUDES, filas)
                    n = len(filas)
                nuevo_usuario(store, normalizar_usuario(usuario_in), limpiar_texto(nombre),
                              [ROL_ADMIN, ROL_HERMES, ROL_CICLOPE], SAL, clave=pin1)
                bit.registrar(store, normalizar_usuario(usuario_in), bit.CONFIG_INICIAL,
                              f"Administrador creado; {n} actores históricos cargados")
            refrescar()
            st.success("Listo. Se creó tu usuario" + (f" y se cargaron {n} actores históricos" if n else "")
                       + ". Ya puedes ingresar con tu usuario y tu contraseña.")
            st.button("Ir al ingreso", type="primary")


# Direcciones de todas las secciones del sistema (lo que va después de la barra en la dirección web)
RUTAS = ["nueva", "mis-solicitudes", "avisos", "hermes", "ciclope", "ti", "consulta", "usuarios", "carga-masiva",
         "auditoria"]


def pantalla_sola(funcion):
    """Muestra una pantalla sin el menú lateral (ingreso, configuración inicial, cambio de contraseña).

    Si se recargó la página estando en una sección (por ejemplo /hermes), esa dirección también abre esta
    pantalla, en lugar del aviso «Page not found». Al ingresar, la persona vuelve a la sección donde estaba.
    """
    paginas = [st.Page(funcion, title="Creación de actores", default=True)]
    paginas += [st.Page(funcion, title="Creación de actores", url_path=r, visibility="hidden") for r in RUTAS]
    st.navigation(paginas, position="hidden").run()


if leer(TAB_USUARIOS).empty:
    pantalla_sola(pantalla_configuracion_inicial)
    st.stop()

@st.cache_resource(show_spinner=False)
def fichas_revocadas() -> set:
    """Fichas de sesión cerradas a propósito (cerrar sesión o inactividad) mientras la app sigue encendida."""
    return set()


def ficha_navegador() -> str:
    try:
        return st.context.cookies.get(ses.NOMBRE_COOKIE, "") or ""
    except Exception:  # noqa: BLE001
        return ""


def renovar_ficha(forzar: bool = False):
    """Guarda o renueva en el navegador la ficha que permite reanudar la sesión."""
    ss = st.session_state
    if "usuario" not in ss:
        return
    if not forzar and time.time() - ss.get("ficha_ts", 0) < ses.RENOVAR_CADA_SEG:
        return
    huella = huella_de(store.read(TAB_USUARIOS) if forzar else leer(TAB_USUARIOS), ss.usuario["usuario"])
    ss.ficha = ses.crear_ficha(ss.usuario["usuario"], huella, SAL)
    ss.ficha_ts = time.time()
    components.html(ses.script_guardar(ss.ficha), height=0)


def registrar_descarga(detalle: str):
    """Deja en la bitácora quién descargó datos y cuántas filas (control 8.15 / 5.12)."""
    bit.registrar(store, (st.session_state.get("usuario") or {}).get("usuario", ""), bit.DESCARGA, detalle)


def cerrar_sesion(por_inactividad: bool = False):
    """Cierra la sesión y la ficha del navegador, para que no se reanude sola."""
    quien = (st.session_state.get("usuario") or {}).get("usuario", "")
    bit.registrar(store, quien, bit.CIERRE_INACTIVIDAD if por_inactividad else bit.CIERRE,
                  f"Después de {MINUTOS_INACTIVIDAD} minutos sin uso" if por_inactividad else "")
    revocadas = fichas_revocadas()
    for f in (st.session_state.get("ficha"), ficha_navegador()):
        if f:
            revocadas.add(f)
    st.session_state.clear()
    st.session_state.sin_reanudar = True
    st.session_state.borrar_ficha = True
    if por_inactividad:
        st.session_state.aviso_sesion = True
    st.rerun()


def marcar_actividad():
    """Cuenta como actividad (también dentro de las secciones que se actualizan solas) y renueva la ficha."""
    st.session_state.ultima_actividad = time.time()
    renovar_ficha()


# Reanudar la sesión si la página se recargó, se cortó la conexión o la app se reinició
if "usuario" not in st.session_state and not st.session_state.get("sin_reanudar"):
    _ficha = ficha_navegador()
    if _ficha and _ficha not in fichas_revocadas():
        _usuarios = leer(TAB_USUARIOS)
        _quien = ses.leer_ficha(_ficha, _usuarios, SAL)
        _datos = datos_sesion(_usuarios, _quien) if _quien else None
        if _datos:
            st.session_state.usuario = _datos
            st.session_state.ultima_actividad = time.time()
            st.session_state.ficha = _ficha
            st.session_state.ficha_ts = time.time() - ses.edad_ficha(_ficha)
            st.session_state.reanudada = True
            bit.registrar(store, _datos["usuario"], bit.SESION_REANUDADA, "Recarga de página o reconexión")

if "usuario" not in st.session_state:
    if st.session_state.pop("borrar_ficha", False):
        components.html(ses.script_borrar(), height=0)
    if st.session_state.pop("aviso_sesion", False):
        st.info(f"Tu sesión se cerró después de {MINUTOS_INACTIVIDAD} minutos sin uso. Ingresa de nuevo.")
    pantalla_sola(pantalla_login)
    st.stop()

# Cierre automático de sesión por inactividad
if time.time() - st.session_state.get("ultima_actividad", time.time()) > MINUTOS_INACTIVIDAD * 60:
    cerrar_sesion(por_inactividad=True)
marcar_actividad()
if st.session_state.pop("reanudada", False):
    st.toast("Retomamos tu sesión donde la dejaste.", icon=":material/history:")


def pantalla_cambio_obligatorio():
    _, centro, _ = st.columns([1, 1.5, 1])
    with centro:
        st.markdown("<div style='height:5vh'></div>", unsafe_allow_html=True)
        encabezado("Crea una contraseña nueva",
                   "Por seguridad debes crear tu propia contraseña antes de continuar. "
                   "La que usaste es temporal o no cumple los requisitos.")
        st.caption(AYUDA_CLAVE)
        with st.form("cambio_obligatorio"):
            c1 = st.text_input("Nueva contraseña", type="password")
            c2 = st.text_input("Repite la nueva contraseña", type="password")
            if st.form_submit_button("Guardar y continuar", type="primary", use_container_width=True):
                err = errores_clave(c1, st.session_state.usuario["usuario"])
                if c1 != c2:
                    err.append("Las dos contraseñas no coinciden.")
                if err:
                    st.error("\n".join(f"- {e}" for e in err))
                else:
                    cambiar_clave(store, st.session_state.usuario["usuario"], c1, SAL)
                    bit.registrar(store, st.session_state.usuario["usuario"], bit.CAMBIO_CLAVE,
                                  "Cambio obligatorio (contraseña temporal)")
                    st.session_state.usuario["debe_cambiar"] = False
                    st.session_state.ficha_ts = 0  # la ficha anterior deja de servir: se crea una nueva
                    refrescar()
                    st.rerun()
        if st.button("Cerrar sesión"):
            cerrar_sesion()


if st.session_state.usuario.get("debe_cambiar"):
    pantalla_sola(pantalla_cambio_obligatorio)
    st.stop()

USUARIO = st.session_state.usuario
ROLES_U = USUARIO["roles"]

# Vista previa por rol (solo administradores): muestra la app como la ve cada rol
VISTAS = {
    "Administrador (mi vista)": None,
    "Solicitante": {ROL_SOLICITANTE},
    "Creación en Hermes": {ROL_SOLICITANTE, ROL_HERMES},
    "Creación en Cíclope": {ROL_SOLICITANTE, ROL_CICLOPE},
    "Designación APC (registro de Itop)": {ROL_SOLICITANTE, ROL_TI},
}
if ROL_ADMIN in ROLES_U:
    with st.sidebar:
        vista_rol = st.selectbox("Ver la app como", list(VISTAS), key="vista_rol",
                                 help="Vista previa para revisar lo que ve cada rol. Lo que hagas en la vista previa "
                                      "se registra con tu usuario, como una acción real.")
    if VISTAS[vista_rol]:
        ROLES_U = VISTAS[vista_rol]
        st.warning(f"Vista previa: estás viendo la app como **{vista_rol}**. Las acciones que hagas son reales y "
                   "quedan registradas con tu nombre. Para volver, elige «Administrador (mi vista)» en la barra lateral.")


# ---------------------------------------------------------------------------
# 1. Nueva solicitud
# ---------------------------------------------------------------------------
# Campos del formulario que se guardan en el borrador (clave del widget sin el sufijo de versión)
CAMPOS_FORM = ["nombre", "tipo_id", "ident", "existe", "ref", "app", "en_ciclope", "tipo_org", "tipo_ent", "cont", "pais",
               "dep", "mun", "dep_txt", "ciudad", "dir", "email", "fijo", "movil", "fuente", "obs"]
SEG_ENTRE_GUARDADOS = 6


def _opciones_validas(n: str, v, form: dict) -> bool:
    """Un valor recuperado solo se pone en una lista si sigue siendo una de sus opciones."""
    listas = {
        "tipo_id": TIPOS_IDENTIFICACION, "existe": ["No", "Sí"], "app": [APP_AMBOS, APP_HERMES],
        "en_ciclope": ["No", "Sí"],
        "tipo_org": TIPOS_ORGANIZACION, "tipo_ent": TIPOS_ENTIDAD, "cont": cat.continentes(),
        "pais": cat.paises_de(form.get("cont")) if form.get("cont") else [], "dep": cat.departamentos(),
        "mun": cat.municipios_de(form.get("dep")) if form.get("dep") else [],
    }
    return v in listas[n] if n in listas else isinstance(v, str)


def leer_borrador(usuario: str) -> dict | None:
    try:
        b = store.read(TAB_BORRADORES)  # sin caché: lo pudo guardar otra pestaña o una sesión anterior
        b = b[b["usuario"] == usuario]
        if b.empty or not b.iloc[0]["datos"]:
            return None
        datos = json.loads(b.iloc[0]["datos"])
        datos["fecha"] = b.iloc[0]["fecha"]
        return datos if (datos.get("carrito") or datos.get("form")) else None
    except Exception:  # noqa: BLE001  un borrador dañado no debe impedir trabajar
        return None


def guardar_borrador(usuario: str, datos: dict | None):
    texto = json.dumps(datos, ensure_ascii=False) if datos else ""
    if len(texto) > 45000:  # una celda de Google admite 50.000 caracteres
        texto = json.dumps({"carrito": datos.get("carrito", [])}, ensure_ascii=False)[:45000]
    fila = {"fecha": ahora(), "datos": texto}
    try:
        store.update(TAB_BORRADORES, "usuario", usuario, fila)
    except KeyError:
        store.append(TAB_BORRADORES, [{"usuario": usuario, **fila}])
    except Exception:  # noqa: BLE001  si falla el guardado no se interrumpe el formulario
        pass


def autoguardar(ss, k, forzar: bool = False):
    """Guarda lo que va escrito (máximo cada pocos segundos) para no perderlo si la sesión se cae."""
    form = {n: ss.get(k(n)) for n in CAMPOS_FORM if ss.get(k(n)) not in (None, "")}
    if form.get("tipo_id") == TIPOS_IDENTIFICACION[0] and len(form) == 1:
        form = {}  # solo el valor por defecto: nada que guardar
    foto = {"carrito": ss.carrito, "form": form}
    if foto == ss.get("borrador_ultimo"):
        return
    if not forzar and time.time() - ss.get("borrador_ts", 0) < SEG_ENTRE_GUARDADOS:
        ss.borrador_pendiente = True
        return
    guardar_borrador(USUARIO["usuario"], foto if (foto["carrito"] or foto["form"]) else None)
    ss.borrador_ultimo, ss.borrador_ts, ss.borrador_pendiente = foto, time.time(), False


def recuperar_borrador(ss, k):
    """Al entrar a Nueva solicitud, trae lo que la persona dejó a medio llenar."""
    if ss.get("borrador_revisado"):
        return
    ss.borrador_revisado = True
    if ss.carrito or any(ss.get(k(n)) for n in CAMPOS_FORM if n != "tipo_id"):
        return
    b = leer_borrador(USUARIO["usuario"])
    if not b:
        return
    ss.carrito = [a for a in b.get("carrito", []) if isinstance(a, dict)]
    form = b.get("form", {})
    for n in CAMPOS_FORM:  # en orden: primero continente y departamento, luego país y municipio
        if n in form and _opciones_validas(n, form[n], form):
            ss[k(n)] = form[n]
    ss.borrador_ultimo = {"carrito": ss.carrito, "form": {n: v for n, v in form.items()}}
    ss.borrador_ts = time.time()
    ss.borrador_aviso = str(b.get("fecha", ""))[:16]


def campos_pendientes(c: dict) -> list[str]:
    """Campos obligatorios que aún faltan, para mostrar el avance mientras se llena."""
    req = [("Nombre", c["nombre"]), ("Identificación", c["ident"] or c["tipo_id"] == TI_DESIGNADO),
           ("¿Ya está en Hermes?", c["existe"]), ("Tipo de organización", c["tipo_org"]),
           ("Tipo de entidad", c["tipo_ent"]), ("Continente", c["continente"]), ("País", c["pais"]),
           ("Departamento / estado", c["depto"]), ("Municipio / ciudad", c["muni"]), ("Dirección", c["direccion"]),
           ("Correo", c["email"]), ("Teléfono fijo", c["fijo"]), ("Teléfono móvil", c["movil"])]
    if c["existe"] == "Sí":
        req.append(("Número de identificación en Hermes", c["referencia"]))
    if c["existe"] == "No" and c["app"] == APP_HERMES:
        req.append(("¿Ya está en Cíclope?", c["en_ciclope"]))
    return [n for n, v in req if not (v if isinstance(v, bool) else limpiar_texto(v))], len(req)


def pagina_nueva():
    encabezado("Nueva solicitud", "Llena los datos del actor y envíalo. Si son varios, agrégalos a la lista y envíalos juntos.")
    ss = st.session_state
    lote_ok = ss.pop("envio_ok", None)
    if lote_ok:
        st.success(f"Solicitud enviada. Lote **{lote_ok}**. Puedes seguirla en *Mis solicitudes*.",
                   icon=":material/check_circle:")
    formulario_solicitud()


@st.fragment
def formulario_solicitud():
    """El formulario se actualiza solo, sin recargar el resto de la página, mientras se escribe."""
    marcar_actividad()
    ss = st.session_state
    ss.setdefault("carrito", [])
    ss.setdefault("fv", 0)
    k = lambda n: f"{n}_{ss.fv}"  # noqa: E731  (claves que se reinician al agregar un actor)
    recuperar_borrador(ss, k)
    if ss.get("borrador_aviso"):
        c1, c2 = st.columns([4, 1], vertical_alignment="center")
        c1.info(f"Recuperamos lo que dejaste a medio llenar el {ss.borrador_aviso}. Puedes seguir donde ibas.",
                icon=":material/history:")
        if c2.button("Empezar de cero", use_container_width=True):
            ss.carrito, ss.fv, ss.borrador_aviso = [], ss.fv + 1, ""
            autoguardar(ss, lambda n: f"{n}_{ss.fv}", forzar=True)
            st.rerun(scope="fragment")

    # --- Paso 1: identificación y búsqueda de duplicados
    paso(1, "Identifica la organización", "Revisamos si ya existe antes de continuar")
    c1, c2, c3 = st.columns([2.2, 1.2, 1.3])
    nombre = c1.text_input("Nombre de la organización *", key=k("nombre"),
                           help="Nombre completo, sin abreviar. La sigla puede ir entre paréntesis.")
    tipo_id = c2.selectbox("Tipo de identificación *", TIPOS_IDENTIFICACION, key=k("tipo_id"),
                           help="NIT: organizaciones colombianas o extranjeras domiciliadas en Colombia (10 dígitos "
                                "con dígito de verificación). NIE o NIF: organizaciones extranjeras no domiciliadas, "
                                "con el número de su país. Designado APC: cuando no tiene número: Designación APC registra el Itop y Cíclope asigna el número.")
    ident = c3.text_input("Identificación (la asigna Cíclope)" if tipo_id == TI_DESIGNADO else "Identificación *",
                          key=k("ident"), disabled=tipo_id == TI_DESIGNADO,
                          placeholder="Sin puntos, guiones ni caracteres especiales",
                          help="Solo letras y números: sin puntos, guiones, espacios ni caracteres especiales. "
                               "NIT: 10 dígitos incluido el dígito de verificación.")
    st.caption(EXPLICACION_ID[tipo_id])
    if tipo_id == TI_NIT:
        st.info("**¿Dónde encuentro el NIT?** En el **RUT** de la organización (DIAN) o en el certificado del "
                "**RUES** de la Cámara de Comercio.", icon=":material/search:")
    if tipo_id != TI_DESIGNADO and caracteres_no_validos(ident, solo_numeros=tipo_id == TI_NIT):
        st.warning("Escribe la identificación sin puntos, guiones ni caracteres especiales"
                   + (": solo números." if tipo_id == TI_NIT else ": solo letras y números."))
    if tipo_id == TI_NIT and limpiar_texto(ident):
        d = solo_digitos(ident)
        if len(d) == 9:
            st.warning("Falta el dígito de verificación: el NIT debe tener 10 dígitos. Búscalo en el RUT o en "
                       "el RUES de la Cámara de Comercio.")
        elif validar_nit(d):
            st.error(f"{validar_nit(d)} Ahora tiene {len(d)} dígito(s).")
        else:
            st.success("NIT válido: 10 dígitos y dígito de verificación correcto.")

    dup = pd.DataFrame()
    if len(limpiar_texto(nombre)) >= 3 or len(solo_digitos(ident)) >= 6:
        dup = mostrar_duplicados(nombre, tipo_id, ident)
        if dup.empty:
            st.success("No se encontraron coincidencias en las solicitudes registradas.")

    # --- Paso 2: validación previa en Hermes
    paso(2, "Validación en Hermes")
    ya_creado_sugerido = not dup.empty and (dup["estado"] == E_CREADO).any()
    if ya_creado_sugerido:
        st.info("Según las coincidencias, este actor podría estar ya creado. Verifícalo en Hermes antes de responder.")
    existe = st.radio("¿El actor ya está creado en Hermes? *", ["No", "Sí"], index=None,
                      horizontal=True, key=k("existe"))
    referencia, aplicativo, en_ciclope = "", None, None
    if existe == "Sí":
        referencia = st.text_input("Número de identificación del actor en Hermes *", key=k("ref"),
                                   help="El número de identificación con el que el actor ya está creado en Hermes.")
        aplicativo = APP_CICLOPE
        st.info("Como ya existe en Hermes, la solicitud irá directamente a creación en **Cíclope**.")
    elif existe == "No":
        aplicativo = st.radio("¿Dónde se debe crear? *", [APP_AMBOS, APP_HERMES], horizontal=True,
                              key=k("app"))
        if aplicativo == APP_HERMES:
            en_ciclope = st.radio("¿El actor ya está creado en Cíclope? *", ["No", "Sí"], index=None,
                                  horizontal=True, key=k("en_ciclope"))
            if en_ciclope == "No":
                aplicativo = APP_AMBOS
                st.info("Como tampoco está en Cíclope, la solicitud se creará en **Hermes y en Cíclope**.")
            elif en_ciclope == "Sí":
                st.info("La solicitud se creará solo en **Hermes**.")

    # --- Paso 3: datos de la plantilla
    paso(3, "Datos de la organización", "Campos de la plantilla de creación de terceros")
    c1, c2 = st.columns(2)
    tipo_org = c1.selectbox("Tipo de organización *", TIPOS_ORGANIZACION, index=None,
                            placeholder="Selecciona…", key=k("tipo_org"))
    tipo_ent = c2.selectbox("Tipo de entidad *", TIPOS_ENTIDAD, index=None,
                            placeholder="Selecciona…", key=k("tipo_ent"))
    aviso_tipo = regla_tipo_identificacion(tipo_org, tipo_id)
    if aviso_tipo:
        st.warning(aviso_tipo + " Corrige el tipo de identificación en el paso 1 o el tipo de organización aquí.")
    en_colombia = tipo_org in (TO_COLOMBIANA, TO_EXT_DOMICILIADA)
    c1, c2, c3, c4 = st.columns(4)
    if en_colombia:
        continente, pais = "Sudamérica", PAIS_COLOMBIA
        c1.text_input("Continente", value=continente, disabled=True, key=k("cont_fijo"))
        c2.text_input("País", value=pais, disabled=True, key=k("pais_fijo"))
    else:
        conts = cat.continentes()
        continente = c1.selectbox("Continente *", conts, index=None, placeholder="Selecciona…", key=k("cont"))
        pais = c2.selectbox("País *", cat.paises_de(continente) if continente else [], index=None,
                            placeholder="Selecciona…", key=k("pais"),
                            help="Holanda y Reino Unido están en Unión Europea.")
    if pais == PAIS_COLOMBIA:
        depto = c3.selectbox("Departamento *", cat.departamentos(), index=None, placeholder="Selecciona…", key=k("dep"))
        muni = c4.selectbox("Municipio *", cat.municipios_de(depto) if depto else [], index=None,
                            placeholder="Selecciona…", key=k("mun"))
    else:
        depto = c3.text_input("Estado / provincia *", key=k("dep_txt"), placeholder="Si no tiene, escribe No aplica",
                              help="El estado, provincia o región del país. Si ese país no los usa, escribe No aplica.")
        muni = c4.text_input("Ciudad *", key=k("ciudad"))
    direccion = st.text_input("Dirección *", key=k("dir"))
    c1, c2, c3 = st.columns([2, 1, 1])
    email = c1.text_input("Correo electrónico de la organización *", key=k("email"),
                          placeholder="Ej.: info@organizacion.org",
                          help="Un solo correo. Preferiblemente institucional genérico (info@, contacto@…).")
    fijo = c2.text_input("Teléfono fijo (solo números) *", key=k("fijo"))
    movil = c3.text_input("Teléfono móvil (solo números) *", key=k("movil"))
    correo_otro = None
    if limpiar_texto(email):
        if not correo_valido(email):
            st.warning("Escribe solo un correo electrónico válido, por ejemplo info@organizacion.org: sin nombres, "
                       "teléfonos, espacios ni varios correos juntos.")
        else:
            correo_otro = correo_en_uso(email, leer(TAB_SOLICITUDES))
            if correo_otro:
                st.error(f"Este correo ya está asociado a otro actor: **{correo_otro['nombre_organizacion']}** "
                         f"(radicado {correo_otro['radicado']}). Usa otro correo de la organización.")
    for nombre_tel, valor_tel in (("fijo", fijo), ("móvil", movil)):
        if caracteres_no_validos(valor_tel, solo_numeros=True):
            st.warning(f"El teléfono {nombre_tel} solo admite números: quita espacios, guiones, paréntesis, "
                       "el signo + o letras.")
    c1, c2 = st.columns(2)
    fuente = c1.text_input("Fuente del dato (opcional)", key=k("fuente"),
                           placeholder="Ej.: página web de la organización, RUES",
                           help="Solo información pública: página web, RUES u otro registro abierto.")
    obs = c2.text_input("Observaciones (opcional)", key=k("obs"),
                        help="Contexto de la solicitud: proyecto, convenio o motivo de la creación.")
    st.caption(":material/public: En la fuente del dato solo va información pública. No pongas archivos, carpetas "
               "ni enlaces internos de APC-Colombia.")
    if fuente_interna(fuente):
        st.error("La fuente parece un archivo o un enlace interno. Escribe una fuente pública, como la página web "
                 "de la organización o el RUES.")

    actor = {
        # Lo que se escribe a mano se guarda limpio y sin tildes; lo que sale de una lista (tipos, continente,
        # país, departamento y municipio de Colombia) se guarda tal cual está en la lista.
        "nombre_organizacion": texto_libre(nombre).upper(), "tipo_identificacion": tipo_id,
        "identificacion": normalizar_identificacion(tipo_id, ident),
        "existe_en_hermes": existe or "", "referencia_hermes_existente": texto_libre(referencia),
        "aplicativo": aplicativo or "", "tipo_organizacion": tipo_org or "", "tipo_entidad": tipo_ent or "",
        "continente": continente or "", "pais": pais or "",
        "departamento": limpiar_texto(depto) if pais == PAIS_COLOMBIA else texto_libre(depto),
        "municipio": limpiar_texto(muni) if pais == PAIS_COLOMBIA else texto_libre(muni),
        "direccion": texto_libre(direccion),
        "email": limpiar_texto(email).lower(), "telefono_fijo": solo_digitos(fijo),
        "telefono_movil": solo_digitos(movil), "fuente_dato": limpiar_texto(fuente),
        "observaciones_solicitante": texto_libre(obs),
    }

    def errores_actor() -> list[str]:
        errores = validar_actor(actor)
        if not existe:
            errores.insert(0, "Responde si el actor ya está creado en Hermes.")
        if existe == "Sí" and not actor["referencia_hermes_existente"]:
            errores.append("Falta: Número de identificación del actor en Hermes.")
        if existe == "No" and k("app") in ss and ss[k("app")] == APP_HERMES and not en_ciclope:
            errores.append("Responde si el actor ya está creado en Cíclope.")
        if fuente_interna(actor["fuente_dato"]):
            errores.append("La fuente del dato debe ser pública: no se permiten archivos ni enlaces internos.")
        if correo_otro:
            errores.append(f"El correo ya está asociado a otro actor ({correo_otro['nombre_organizacion']}).")
        if actor["email"] and any(a["email"] == actor["email"] for a in ss.carrito):
            errores.append("Este correo ya está en otro actor de la lista que vas a enviar.")
        if not dup.empty and (dup["coincidencia"] == "Misma identificación").any():
            errores.append("Ya existe un actor con esta identificación: no se puede solicitar de nuevo.")
        if actor["identificacion"] and any(a["identificacion"] == actor["identificacion"] for a in ss.carrito):
            errores.append("Este actor ya está en la lista que vas a enviar.")
        return errores

    # --- Avance del formulario y acciones
    faltan, total = campos_pendientes({
        "nombre": nombre, "ident": ident, "tipo_id": tipo_id, "existe": existe, "referencia": referencia,
        "app": ss.get(k("app")), "en_ciclope": en_ciclope, "tipo_org": tipo_org, "tipo_ent": tipo_ent,
        "continente": continente, "pais": pais, "depto": depto, "muni": muni, "direccion": direccion,
        "email": email, "fijo": fijo, "movil": movil})
    vacio = len(faltan) == total
    st.divider()
    if vacio:
        st.caption("Llena los campos marcados con * para continuar.")
    else:
        st.progress((total - len(faltan)) / total,
                    text=f"Datos del actor: {total - len(faltan)} de {total} campos obligatorios completos")
        st.caption(("Faltan: " + ", ".join(faltan) + ".") if faltan else
                   "Todo listo. Puedes enviar la solicitud o agregar otro actor.")
    n_envio = len(ss.carrito) + (0 if vacio else 1)
    b1, b2, b3 = st.columns([1.6, 1.4, 1])
    enviar = b1.button(f"Enviar solicitud ({n_envio} actor{'es' if n_envio != 1 else ''})" if n_envio else
                       "Enviar solicitud", type="primary", use_container_width=True, disabled=not n_envio)
    agregar = b2.button("Agregar y llenar otro actor", use_container_width=True, disabled=vacio,
                        help="Guarda este actor en la lista y deja el formulario listo para el siguiente.")
    if b3.button("Limpiar formulario", use_container_width=True, disabled=vacio):
        ss.fv += 1
        autoguardar(ss, lambda n: f"{n}_{ss.fv}", forzar=True)
        st.rerun(scope="fragment")

    if agregar or (enviar and not vacio):
        errores = errores_actor()
        if errores:
            st.error("Corrige lo siguiente:\n\n" + "\n".join(f"- {e}" for e in errores))
            enviar = agregar = False
        else:
            ss.carrito.append(actor)
            ss.fv += 1
            if agregar:
                ss.borrador_aviso = ""
                autoguardar(ss, lambda n: f"{n}_{ss.fv}", forzar=True)
                st.toast(f"Agregado a la lista: {actor['nombre_organizacion']}")
                st.rerun(scope="fragment")
    if enviar and ss.carrito:
        with st.spinner("Enviando…"):
            lote = crear_solicitudes(store, ss.carrito, USUARIO)
        ss.carrito, ss.borrador_aviso = [], ""
        guardar_borrador(USUARIO["usuario"], None)
        ss.borrador_ultimo, ss.borrador_ts = {"carrito": [], "form": {}}, time.time()
        ss.envio_ok = lote
        refrescar()
        st.rerun()

    # --- Lista por enviar
    if ss.carrito:
        st.subheader(f"Lista por enviar ({len(ss.carrito)})")
        vista = pd.DataFrame(ss.carrito)[["nombre_organizacion", "tipo_identificacion", "identificacion",
                                           "pais", "municipio", "aplicativo"]]
        tabla(vista)
        quitar = st.selectbox("Quitar de la lista", [""] + [a["nombre_organizacion"] for a in ss.carrito],
                              label_visibility="collapsed", format_func=lambda x: x or "Quitar un actor de la lista…",
                              key=f"quitar_{len(ss.carrito)}")
        if quitar:
            ss.carrito = [a for a in ss.carrito if a["nombre_organizacion"] != quitar]
            autoguardar(ss, k, forzar=True)
            st.rerun(scope="fragment")
    autoguardar(ss, k)
    if ss.get("borrador_pendiente") or ss.get("borrador_ts"):
        st.caption(":material/cloud_done: Lo que escribes se guarda solo: si la sesión se cae, lo recuperas al volver."
                   if not ss.get("borrador_pendiente") else ":material/cloud_sync: Guardando borrador…")


# ---------------------------------------------------------------------------
# 2. Mis solicitudes (seguimiento)
# ---------------------------------------------------------------------------
def pagina_mis():
    encabezado("Mis solicitudes", "Estado de cada actor que has solicitado y lo que debes corregir.")
    df = leer(TAB_SOLICITUDES)
    mias = df[(df["usuario_solicitante"].fillna("").str.lower() == USUARIO["usuario"]) |
              ((df["usuario_solicitante"].fillna("") == "") &
               (df["solicitante"].str.lower() == USUARIO["nombre"].lower()))]
    if mias.empty:
        st.info("No tienes solicitudes registradas.")
        return
    c = st.columns(4)
    c[0].metric("En trámite", int(mias["estado"].isin([e for e in ESTADOS_ABIERTOS if e != E_DEVUELTA]).sum()))
    c[1].metric("Devueltas", int((mias["estado"] == E_DEVUELTA).sum()))
    c[2].metric("Creadas", int((mias["estado"] == E_CREADO).sum()))
    c[3].metric("Total", len(mias))

    devueltas = mias[mias["estado"] == E_DEVUELTA]
    if not devueltas.empty:
        st.subheader("Devueltas para corrección")
        for _, r in devueltas.iterrows():
            with st.expander(f"{r['nombre_organizacion']} (radicado {r['radicado']})", expanded=True):
                st.error(f"Motivo: {r['observaciones_revision']}")
                form_correccion(r.to_dict())

    st.subheader("Seguimiento")
    seguimiento_mis(mias)


@st.fragment
def seguimiento_mis(mias: pd.DataFrame):
    marcar_actividad()
    filtro = filtro_estados(mias, ESTADOS, "pills_mis")
    texto = st.text_input("Buscar por nombre, identificación o lote", placeholder="Escribe para buscar…")
    v = mias if not filtro else mias[mias["estado"].isin(filtro)]
    v = filtrar_texto(v, texto).sort_values("fecha_solicitud", ascending=False)
    if v.empty:
        st.info("Sin resultados con esos filtros.")
        return
    leyenda_estados()
    ev = tabla(v[["radicado", "nombre_organizacion", "estado", "aplicativo", "fecha_solicitud",
                  "fecha_actualizacion"]], on_select="rerun", selection_mode="single-row", key=clave_tabla("tabla_mis", v))
    if not filas_elegidas(ev, v):
        st.caption(":material/touch_app: Haz clic en la casilla de una fila para ver su detalle, su historial o pedir una corrección.")
    elegidas = filas_elegidas(ev, v)
    if elegidas:
        r = v.iloc[elegidas[0]].to_dict()
        with st.container(border=True):
            ficha_actor(r)
            form_solicitar_correccion(r)
            st.markdown("**Historial**")
            historial_de(r["radicado"])


def campos_editables(r: dict) -> dict:
    """Campos del actor que se pueden corregir (va dentro de un st.form)."""
    c1, c2 = st.columns(2)
    nombre = c1.text_input("Nombre", r["nombre_organizacion"])
    ident = c2.text_input("Identificación", r["identificacion"],
                          disabled=r["tipo_identificacion"] == TI_DESIGNADO and not r["identificacion"])
    c1, c2, c3 = st.columns(3)
    direccion = c1.text_input("Dirección", r["direccion"])
    email = c2.text_input("Correo", r["email"])
    tipo_ent = c3.selectbox("Tipo de entidad", TIPOS_ENTIDAD,
                            index=TIPOS_ENTIDAD.index(r["tipo_entidad"]) if r["tipo_entidad"] in TIPOS_ENTIDAD else 0)
    c1, c2, c3, c4 = st.columns(4)
    depto = c1.text_input("Departamento / estado", r["departamento"])
    muni = c2.text_input("Municipio / ciudad", r["municipio"])
    fijo = c3.text_input("Teléfono fijo", r["telefono_fijo"])
    movil = c4.text_input("Teléfono móvil", r["telefono_movil"])
    colombia = r.get("pais") == PAIS_COLOMBIA
    return {"nombre_organizacion": texto_libre(nombre).upper(),
            "identificacion": normalizar_identificacion(r["tipo_identificacion"], ident) or r["identificacion"],
            "tipo_entidad": tipo_ent, "direccion": texto_libre(direccion), "email": limpiar_texto(email).lower(),
            "departamento": limpiar_texto(depto) if colombia else texto_libre(depto),
            "municipio": limpiar_texto(muni) if colombia else texto_libre(muni),
            "telefono_fijo": solo_digitos(fijo), "telefono_movil": solo_digitos(movil)}


def errores_correccion(r: dict, nuevos: dict) -> list[str]:
    previos = set(validar_actor(r))  # problemas que el registro ya traía (p. ej. histórico incompleto)
    errores = [e for e in validar_actor({**r, **nuevos}) if e not in previos]
    if nuevos["identificacion"] and nuevos["identificacion"] != r["identificacion"]:
        d = buscar_duplicados("", r["tipo_identificacion"], nuevos["identificacion"], leer(TAB_SOLICITUDES),
                              leer(TAB_ACTORES_CICLOPE), excluir_radicado=r["radicado"])
        if not d.empty:
            errores.append("La nueva identificación ya pertenece a otro actor registrado.")
    if nuevos["email"] and nuevos["email"] != str(r.get("email", "")).lower():
        otro = correo_en_uso(nuevos["email"], leer(TAB_SOLICITUDES), excluir_radicado=r["radicado"])
        if otro:
            errores.append(f"El correo ya está asociado a otro actor ({otro['nombre_organizacion']}).")
    return errores


def form_correccion(r: dict):
    """Solicitud devuelta: el solicitante corrige y la reenvía."""
    with st.form(f"corr_{r['radicado']}"):
        nuevos = campos_editables(r)
        comentario = st.text_input("Comentario sobre la corrección")
        if st.form_submit_button("Reenviar corregida", type="primary"):
            errores = errores_correccion(r, nuevos)
            if errores:
                st.error("\n".join(f"- {e}" for e in errores))
            else:
                reenviar_corregida(store, r, nuevos, USUARIO, limpiar_texto(comentario))
                refrescar()
                st.success("Reenviada.")
                st.rerun()


def tabla_cambios(r: dict):
    diff = leer_diff(r)
    if diff:
        tabla(pd.DataFrame([{"Campo": CAMPOS.get(k, k), "Dato actual": a or "—", "Corrección": b or "—"}
                            for k, (a, b) in diff.items()]))


def form_solicitar_correccion(r: dict):
    """Corrección de un actor en trámite o ya creado: se avisa a Hermes y/o Cíclope."""
    if r.get("correccion_estado"):
        st.warning(f"Hay una corrección {r['correccion_estado'].lower()}. Motivo: {r.get('correccion_motivo') or '—'}")
        tabla_cambios(r)
        return
    if r["estado"] in (E_ANULADA, E_DEVUELTA):
        return
    with st.expander("Corregir datos de este actor"):
        st.caption("Si el actor aún no está creado, la corrección se aplica de inmediato. Si ya está creado, "
                   "llega a quien crea en Hermes o en Cíclope para que la aplique, y te avisamos cuando quede lista.")
        with st.form(f"solcorr_{r['radicado']}"):
            nuevos = campos_editables(r)
            motivo = st.text_input("¿Qué se corrige y por qué? *", placeholder="Ej.: el NIT tenía un dígito errado")
            if st.form_submit_button("Enviar corrección", type="primary"):
                errores = errores_correccion(r, nuevos)
                if not motivo.strip():
                    errores.insert(0, "Escribe el motivo de la corrección.")
                if errores:
                    st.error("\n".join(f"- {e}" for e in errores))
                else:
                    try:
                        msg = solicitar_correccion(store, r, nuevos, limpiar_texto(motivo), USUARIO, leer(TAB_USUARIOS))
                    except ValueError as e:
                        st.warning(str(e))
                    else:
                        refrescar()
                        st.success(f"Corrección enviada. {msg}")


def seccion_correcciones(rol: str, df: pd.DataFrame):
    pendiente = C_PEND_HERMES if rol == ROL_HERMES else C_PEND_CICLOPE
    sistema = "Hermes" if rol == ROL_HERMES else "Cíclope"
    corr = df[df["correccion_estado"] == pendiente].sort_values("correccion_fecha")
    if corr.empty:
        return
    st.subheader(f"Correcciones por aplicar ({len(corr)})")
    st.caption(f"Actores ya creados cuyos datos cambiaron. Aplica el cambio en {sistema} y confírmalo aquí.")
    for _, fila_c in corr.iterrows():
        r = fila_c.to_dict()
        with st.expander(f"{r['nombre_organizacion']} (radicado {r['radicado']}), pedida por {r['solicitante']}"):
            st.markdown(f"**Motivo:** {r.get('correccion_motivo') or '—'}  \n"
                        f"**{r['tipo_identificacion']}:** {r['identificacion'] or '—'}"
                        + (f"  \n**Código {sistema}:** {r.get('codigo_hermes' if rol == ROL_HERMES else 'codigo_ciclope')}"
                           if r.get('codigo_hermes' if rol == ROL_HERMES else 'codigo_ciclope') else ""))
            tabla_cambios(r)
            c1, c2 = st.columns([1, 2])
            if c1.button(f"Corrección aplicada en {sistema}", key=f"ap_{rol}_{r['radicado']}", type="primary"):
                msg = aplicar_correccion(store, r, rol, USUARIO, leer(TAB_USUARIOS))
                refrescar()
                st.toast(msg)
                st.rerun()
            with c2.popover("Rechazar corrección"):
                motivo = st.text_input("Motivo del rechazo", key=f"rmot_{rol}_{r['radicado']}")
                if st.button("Rechazar", key=f"rech_{rol}_{r['radicado']}"):
                    if not motivo.strip():
                        st.error("Escribe el motivo: el solicitante lo recibirá.")
                    else:
                        rechazar_correccion(store, r, rol, USUARIO, motivo.strip())
                        refrescar()
                        st.rerun()
    st.divider()


# ---------------------------------------------------------------------------
# 3. Bandejas de trabajo (Hermes / Cíclope)
# ---------------------------------------------------------------------------
def pagina_bandeja(rol: str):
    es_hermes = rol == ROL_HERMES
    if es_hermes:
        encabezado("Bandeja de Hermes", "Solicitudes por validar y crear en Hermes, de la más antigua a la más reciente.")
    else:
        encabezado("Bandeja de Cíclope", "Actores listos para crear en Cíclope.")
    df = leer(TAB_SOLICITUDES)
    seccion_correcciones(rol, df)
    cola_bandeja(rol, df)


def cola_rol(df: pd.DataFrame, rol: str) -> pd.DataFrame:
    """Solicitudes en la bandeja de un rol. «Itop en trámite» se reparte: los Designado que esperan su número
    están en Cíclope (que les asigna la identificación); el resto, en Hermes."""
    espera = (df["tipo_identificacion"] == TI_DESIGNADO) & (df["identificacion"].fillna("").astype(str).str.strip() == "")
    itop = df["estado"] == E_ITOP
    if rol == ROL_HERMES:
        return df[df["estado"].isin(COLA_HERMES) & ~(itop & espera)]
    if rol == ROL_CICLOPE:
        return df[(df["estado"] == E_PEND_CICLOPE) | (itop & espera)]
    return df[(df["estado"] == E_PEND_DESIG) & (df["tipo_identificacion"] == TI_DESIGNADO)]


@st.fragment
def cola_bandeja(rol: str, df: pd.DataFrame):
    """La tabla y la gestión se actualizan solas al filtrar o seleccionar, sin recargar toda la página."""
    marcar_actividad()
    es_hermes = rol == ROL_HERMES
    cola = cola_rol(df, rol).copy()
    if cola.empty:
        st.success("No hay solicitudes pendientes en esta bandeja.")
        return
    cola["dias"] = dias_sin_movimiento(cola)

    estados_cola = COLA_HERMES if es_hermes else COLA_CICLOPE
    cols = st.columns(len(estados_cola) + 1)
    for c, e in zip(cols, estados_cola):
        c.metric(e, int((cola["estado"] == e).sum()))
    cols[-1].metric(f"Más de {DIAS_ALERTA} días", int((cola["dias"] > DIAS_ALERTA).sum()))

    f_estado = filtro_estados(cola, estados_cola, f"pills_{rol}")
    n_desig = int((cola["tipo_identificacion"] == TI_DESIGNADO).sum())
    solo_desig = (not es_hermes and n_desig > 0 and
                  st.toggle(f"Ver solo actores Designado APC ({n_desig})", key=f"solo_desig_{rol}"))
    c2, c3 = st.columns([1.4, 2])
    f_sol = c2.multiselect("Solicitante", sorted(cola["solicitante"].unique()), placeholder="Todos")
    texto = c3.text_input("Buscar (nombre, identificación, lote)", placeholder="Escribe para buscar…")
    v = cola
    if f_estado:
        v = v[v["estado"].isin(f_estado)]
    if f_sol:
        v = v[v["solicitante"].isin(f_sol)]
    if solo_desig:
        v = v[v["tipo_identificacion"] == TI_DESIGNADO]
    v = filtrar_texto(v, texto).sort_values(["dias", "fecha_solicitud"], ascending=[False, True]).reset_index(drop=True)
    if v.empty:
        st.info("Sin resultados con esos filtros.")
        return

    leyenda_estados()
    ev = tabla(
        v[["radicado", "nombre_organizacion", "estado", "tipo_identificacion", "identificacion", "pais",
           "aplicativo", "solicitante", "dias"]],
        on_select="rerun", selection_mode="multi-row", key=clave_tabla(f"tabla_{rol}", v),
    )
    elegidas = filas_elegidas(ev, v)
    sel = v.iloc[elegidas] if elegidas else v.iloc[0:0]

    c1, c2 = st.columns(2)
    c1.download_button("Descargar cola en Excel (formato plantilla)", generar_excel(v),
                       file_name=f"cola_{rol}_{datetime.now():%Y%m%d}.xlsx", use_container_width=True,
                       on_click=registrar_descarga, args=(f"Cola de {rol} en Excel ({len(v)} filas)",))
    if sel.empty:
        st.caption(":material/touch_app: Marca la casilla de una fila para gestionarla, o de varias para "
                   "tomarlas en revisión o marcarlas creadas de una vez.")
        return
    c2.download_button(f"Descargar selección en Excel ({len(sel)})", generar_excel(sel),
                       file_name=f"seleccion_{rol}_{datetime.now():%Y%m%d_%H%M}.xlsx",
                       use_container_width=True, type="primary",
                       on_click=registrar_descarga, args=(f"Selección de {rol} en Excel ({len(sel)} filas)",))

    filas = sel.to_dict("records")
    if len(filas) > 1:
        st.subheader(f"Acciones para {len(filas)} solicitudes")
        b = st.columns(3)
        if es_hermes:
            if b[0].button("Tomar en revisión", use_container_width=True):
                ejecutar(filas, "tomar")
            if b[1].button("Marcar creadas en Hermes", use_container_width=True):
                if any(f["tipo_identificacion"] == TI_DESIGNADO and not f["identificacion"] for f in filas):
                    st.error("Hay actores Designado que aún no tienen la identificación asignada por Cíclope: "
                             "quítalos de la selección.")
                else:
                    ejecutar(filas, "creado_hermes")
        else:
            if b[0].button("Marcar creadas en Cíclope", use_container_width=True):
                if any(espera_designacion(f) for f in filas):
                    st.error("Hay actores Designado que esperan su número de identificación: asígnalo uno por uno "
                             "y quítalos de la selección.")
                else:
                    ejecutar(filas, "creado_ciclope")
        st.caption("Para registrar códigos o devolver, selecciona una sola fila.")
        return

    r = filas[0]
    with st.container(border=True):
        ficha_actor(r)
        st.markdown("**Posibles duplicados**")
        d = buscar_duplicados(r["nombre_organizacion"], r["tipo_identificacion"], r["identificacion"],
                              df, leer(TAB_ACTORES_CICLOPE), excluir_radicado=r["radicado"])
        if d.empty:
            st.caption("Sin coincidencias.")
        else:
            tabla(d)
        with st.expander("Historial"):
            historial_de(r["radicado"])

    st.subheader("Gestionar")
    if es_hermes:
        t1, t2, t3 = st.tabs(["Registrar creación", "Revisión", "Devolver"])
        with t1:
            espera_ti = r["tipo_identificacion"] == TI_DESIGNADO and not r["identificacion"]
            if espera_ti:
                st.info("Este actor es **Designado APC Colombia - GIT de TI** y aún no tiene número. Designación APC "
                        "registra el Itop, Cíclope le asigna el número y luego llega aquí para crearlo.",
                        icon=":material/hourglass_top:")
            else:
                with st.form("f_creado_h"):
                    if r["tipo_identificacion"] == TI_DESIGNADO:
                        st.markdown(f"Identificación asignada por Cíclope: **{r['identificacion']}**")
                    codigo = st.text_input("Código o ID asignado en Hermes (opcional)")
                    destino = "Pendiente en Cíclope" if r["aplicativo"] == APP_AMBOS else "Creado"
                    st.caption(f"Pasará a: **{destino}**")
                    if st.form_submit_button("Registrar creación en Hermes", type="primary"):
                        ejecutar([r], "creado_hermes", datos={"codigo_hermes": codigo.strip()})
        with t2:
            if r["estado"] == E_SOLICITADA and st.button("Tomar en revisión"):
                ejecutar([r], "tomar")
            if r["estado"] != E_SOLICITADA:
                st.caption("Ya está en revisión.")
            if r["tipo_identificacion"] == TI_DESIGNADO and r["identificacion"]:
                st.caption(f"Ya se asignó la identificación **{r['identificacion']}**"
                           + (f" ({r.get('responsable_ti')}, {str(r.get('fecha_id_ti'))[:16]})."
                              if r.get("responsable_ti") else "."))
        with t3:
            form_devolucion(r)
    elif r["estado"] == E_ITOP and espera_designacion(r):
        t1, t2 = st.tabs(["Asignar identificación", "Devolver"])
        with t1:
            form_asignar_id(r, df)
        with t2:
            form_devolucion(r)
    else:
        t1, t2 = st.tabs(["Registrar creación", "Devolver"])
        with t1:
            with st.form("f_creado_c"):
                codigo = st.text_input("Código o ID asignado en Cíclope (opcional)")
                if st.form_submit_button("Registrar creación en Cíclope", type="primary"):
                    ejecutar([r], "creado_ciclope", datos={"codigo_ciclope": codigo.strip()})
        with t2:
            form_devolucion(r)


def pagina_bandeja_ti():
    encabezado("Bandeja de Designación APC", "Actores «Designado APC Colombia - GIT de TI» que llegan del formulario "
               "sin número. Aquí se registra el Itop; luego Cíclope les asigna el número, Hermes los crea y vuelven a Cíclope.")
    df = leer(TAB_SOLICITUDES)
    designados = df[df["tipo_identificacion"] == TI_DESIGNADO]
    cola = designados[designados["estado"] == E_PEND_DESIG].copy()
    en_ciclope = designados[(designados["estado"] == E_ITOP) & (designados["identificacion"].fillna("") == "")]
    m = st.columns(3)
    m[0].metric("Por registrar Itop", len(cola))
    m[1].metric("En Cíclope, esperando identificación", len(en_ciclope))
    cola["dias"] = dias_sin_movimiento(cola) if not cola.empty else []
    m[2].metric(f"Más de {DIAS_ALERTA} días", int((cola["dias"] > DIAS_ALERTA).sum()) if not cola.empty else 0)
    t1, t2 = st.tabs([f"Por registrar Itop ({len(cola)})", f"Seguimiento de actores Designado ({len(designados)})"])
    with t1:
        if cola.empty:
            st.success("No hay actores esperando el registro del Itop.")
        else:
            cola_ti(cola, df)
    with t2:
        seguimiento_ti(designados)


@st.fragment
def seguimiento_ti(designados: pd.DataFrame):
    """Todos los actores Designado: en qué va cada uno, desde la solicitud hasta su creación."""
    marcar_actividad()
    if designados.empty:
        st.caption("Aún no hay actores Designado.")
        return
    st.caption("Aquí ves en qué va cada actor Designado. Cuando uno queda creado en Hermes o en todos los "
               "sistemas, también te llega un aviso.")
    filtro = filtro_estados(designados, ESTADOS, "pills_ti_seg")
    texto = st.text_input("Buscar (nombre, identificación o radicado)", placeholder="Escribe para buscar…",
                          key="buscar_ti_seg")
    v = designados if not filtro else designados[designados["estado"].isin(filtro)]
    if texto:
        v = filtrar_texto(v, texto, ["nombre_organizacion", "identificacion", "radicado", "lote"])
    v = v.sort_values("fecha_actualizacion", ascending=False)
    tabla(v[["radicado", "nombre_organizacion", "numero_itop", "identificacion", "estado", "responsable_ti", "fecha_id_ti",
             "fecha_creado_hermes", "fecha_creado_ciclope"]])


@st.fragment
def cola_ti(cola: pd.DataFrame, df: pd.DataFrame):
    marcar_actividad()
    texto = st.text_input("Buscar (nombre o radicado)", placeholder="Escribe para buscar…")
    v = cola.sort_values("fecha_actualizacion")
    if texto:
        v = filtrar_texto(v, texto, ["nombre_organizacion", "radicado", "lote", "numero_itop"])
    ev = tabla(v[["radicado", "nombre_organizacion", "pais", "numero_itop", "solicitante", "fecha_actualizacion",
                  "dias"]], on_select="rerun", selection_mode="single-row", key=clave_tabla("tabla_ti", v))
    elegidas = filas_elegidas(ev, v)
    if not elegidas:
        st.caption(":material/touch_app: Marca la casilla de una fila para registrar su número de Itop.")
        return
    r = v.iloc[elegidas[0]].to_dict()
    with st.container(border=True):
        ficha_actor(r)
        t1, t2 = st.tabs(["Registrar Itop", "Devolver"])
        with t1:
            with st.form("f_itop"):
                st.markdown("**Este actor es Designado APC Colombia - GIT de TI y no tiene número.**")
                itop = st.text_input("Número de Itop *", r.get("numero_itop", ""))
                st.caption("Pasará a la **Bandeja de Cíclope** para que le asigne el número de identificación. Después irá a "
                           + ("creación en **Cíclope**." if r["aplicativo"] == APP_CICLOPE else
                              "**Hermes**" + (" y, después de crearse allí, volverá a Cíclope." if r["aplicativo"] == APP_AMBOS else ".")))
                if st.form_submit_button("Registrar Itop y enviar a Cíclope", type="primary"):
                    if not limpiar_texto(itop):
                        st.error("Escribe el número de Itop.")
                    else:
                        ejecutar([r], "itop", datos={"numero_itop": limpiar_texto(itop),
                                                     "avisar_a": usuarios_rol(leer(TAB_USUARIOS), ROL_CICLOPE)})
        with t2:
            form_devolucion(r)
        with st.expander("Historial"):
            historial_de(r["radicado"])


def form_asignar_id(r, df):
    """Cíclope asigna el número de identificación a un actor Designado que ya tiene Itop."""
    if r.get("numero_itop"):
        st.markdown(f"Itop registrado por Designación APC: **{r['numero_itop']}**")
    with st.form("f_asignar_id"):
        nuevo_id = st.text_input("Número de identificación asignado *",
                                 placeholder="Solo letras y números, sin puntos, guiones ni caracteres especiales")
        st.caption("Se guardará en la base de datos y la solicitud pasará a "
                   + ("creación aquí en **Cíclope**." if r["aplicativo"] == APP_CICLOPE else
                      "la **Bandeja de Hermes** para crearla" + (" y después a Cíclope." if r["aplicativo"] == APP_AMBOS else ".")))
        if st.form_submit_button("Guardar identificación y enviar", type="primary"):
            valor = re.sub(r"[\s.\-_/]", "", nuevo_id.strip()).upper()
            otros = df[(df["identificacion"].astype(str).str.upper() == valor) & (df["radicado"] != r["radicado"])]
            if not valor:
                st.error("Escribe el número de identificación.")
            elif not re.fullmatch(r"[A-Z0-9]+", valor):
                st.error("Solo letras y números, sin puntos, guiones ni caracteres especiales.")
            elif not otros.empty:
                st.error(f"Ese número ya pertenece a otro actor: {otros.iloc[0]['nombre_organizacion']} "
                         f"(radicado {otros.iloc[0]['radicado']}).")
            else:
                ejecutar([r], "asignar_id", datos={
                    "identificacion": valor, "avisar_a": usuarios_rol(
                        leer(TAB_USUARIOS), ROL_CICLOPE if r["aplicativo"] == APP_CICLOPE else ROL_HERMES)})


def form_devolucion(r):
    """Devolución al solicitante: causal de una lista y, si se quiere, el detalle escrito."""
    with st.form("f_devolver"):
        causal = st.selectbox("Causal de la devolución *", CAUSALES_DEVOLUCION, index=None,
                              placeholder="Selecciona la causal…")
        detalle = st.text_area("Motivo o detalle", height=80,
                               placeholder="Explica qué debe corregir el solicitante (obligatorio si eliges «Otro motivo»)")
        if st.form_submit_button("Devolver al solicitante"):
            detalle = limpiar_texto(detalle)
            if not causal:
                st.error("Elige la causal de la devolución.")
            elif causal == CAUSAL_OTRA and not detalle:
                st.error("Escribe el motivo: el solicitante lo recibirá.")
            else:
                texto = causal if causal != CAUSAL_OTRA else ""
                texto = ". ".join(t for t in (texto, detalle) if t)
                ejecutar([r], "devolver", observacion=texto, datos={"causal": causal})


def form_motivo(r, accion, etiqueta):
    with st.form(f"f_{accion}"):
        motivo = st.text_area("Motivo *", height=80)
        if st.form_submit_button(etiqueta):
            if not motivo.strip():
                st.error("Escribe el motivo: el solicitante lo recibirá.")
            else:
                ejecutar([r], accion, observacion=motivo.strip())


def ejecutar(filas, accion, observacion="", datos=None):
    if accion in ("creado_hermes", "creado_ciclope") and any(
            f.get("tipo_identificacion") == TI_DESIGNADO for f in filas):
        datos = {**(datos or {}), "avisar_ti": usuarios_rol(leer(TAB_USUARIOS), ROL_TI)}
    try:
        with st.spinner("Guardando…"):
            n = aplicar_accion(store, filas, accion, USUARIO, observacion, datos)
    except Exception as e:  # noqa: BLE001
        refrescar()
        st.error("No se pudo guardar el cambio porque la hoja de Google no respondió. Espera unos segundos y "
                 "vuelve a intentarlo; no hace falta recargar la página.", icon=":material/cloud_off:")
        with st.expander("Detalle técnico"):
            st.code(f"{type(e).__name__}: {e}")
        return
    refrescar()
    st.toast(f"{n} solicitud(es) actualizada(s).")
    st.rerun()


# ---------------------------------------------------------------------------
# 4. Consulta general e indicadores
# ---------------------------------------------------------------------------
def pagina_consulta():
    encabezado("Consulta general", "Todas las solicitudes, incluido el histórico de la plantilla.")
    df = leer(TAB_SOLICITUDES).copy()
    df["dias"] = dias_sin_movimiento(df)
    abiertas = df[df["estado"].isin(ESTADOS_ABIERTOS)]
    c = st.columns(5)
    c[0].metric("Total registros", len(df))
    c[1].metric("Abiertas", len(abiertas))
    c[2].metric("Pendientes Hermes", len(cola_rol(df, ROL_HERMES)))
    c[3].metric("Pendientes Cíclope", len(cola_rol(df, ROL_CICLOPE)))
    c[4].metric(f"Abiertas > {DIAS_ALERTA} días", int((abiertas["dias"] > DIAS_ALERTA).sum()))

    c1, c2, c3, c4 = st.columns(4)
    f_est = c1.multiselect("Estado", ESTADOS, placeholder="Todos")
    f_app = c2.multiselect("Aplicativo", [APP_HERMES, APP_CICLOPE, APP_AMBOS], placeholder="Todos")
    f_sol = c3.multiselect("Solicitante", sorted(df["solicitante"].unique()), placeholder="Todos")
    texto = c4.text_input("Buscar")
    v = df
    if f_est:
        v = v[v["estado"].isin(f_est)]
    if f_app:
        v = v[v["aplicativo"].isin(f_app)]
    if f_sol:
        v = v[v["solicitante"].isin(f_sol)]
    v = filtrar_texto(v, texto).sort_values("fecha_solicitud", ascending=False)
    leyenda_estados()
    ev = tabla(v[["radicado", "nombre_organizacion", "estado", "identificacion", "pais", "aplicativo",
                  "solicitante", "fecha_solicitud", "dias"]],
               on_select="rerun", selection_mode="single-row", key=clave_tabla("tabla_consulta", v))
    c1, c2 = st.columns(2)
    c1.download_button(f"Descargar Excel formato plantilla ({len(v)} filas)", generar_excel(v),
                       file_name=f"actores_{datetime.now():%Y%m%d}.xlsx", use_container_width=True,
                       on_click=registrar_descarga, args=(f"Consulta general en Excel ({len(v)} filas)",))
    c2.download_button("Descargar CSV con todos los campos",
                       df_seguro(v.drop(columns=["correo_solicitante"], errors="ignore")).to_csv(index=False).encode("utf-8-sig"),
                       file_name=f"actores_completo_{datetime.now():%Y%m%d}.csv", use_container_width=True,
                       on_click=registrar_descarga, args=(f"Consulta general en CSV ({len(v)} filas)",))
    elegidas = filas_elegidas(ev, v)
    if elegidas:
        r = v.iloc[elegidas[0]].to_dict()
        with st.container(border=True):
            ficha_actor(r)
            historial_de(r["radicado"])

    with st.expander("Indicadores por solicitante"):
        res = df.pivot_table(index="solicitante", columns="estado", values="radicado", aggfunc="count", fill_value=0)
        st.dataframe(res, use_container_width=True)


# ---------------------------------------------------------------------------
# 5. Usuarios (administración)
# ---------------------------------------------------------------------------
def pagina_carga_masiva():
    encabezado("Carga masiva", "Sube un Excel con el formato de la plantilla de creación de terceros para "
                               "agregar varios actores de una vez.")
    st.markdown(
        "- Los datos se leen de la hoja **Organización**, desde la fila 8, con las mismas columnas de la plantilla.\n"
        "- Si la columna *Estado* dice **Creado**, el actor se registra como ya creado (histórico). "
        "Si está vacía, entra a la bandeja de Hermes como **Solicitud realizada**.\n"
        "- Los actores que ya existen en el sistema (por identificación, o por nombre si no tienen identificación) "
        "**no se duplican**. Puedes omitirlos o **actualizar sus datos** con los del archivo; antes de guardar se "
        "muestra qué cambia en cada uno.")
    with open(PLANTILLA_BASE, "rb") as f:
        st.download_button("Descargar plantilla vacía", f.read(), file_name="plantilla_carga_masiva.xlsx")

    archivo = st.file_uploader("Excel con los actores", type=["xlsx"], key="carga_masiva")
    if archivo is None:
        return
    marca = datetime.now().strftime("%y%m%d%H%M")
    try:
        filas = leer_historico(archivo, prefijo=f"CM{marca}", lote=f"CARGA-{marca}", origen="Carga masiva")
    except KeyError:
        st.error("El archivo no tiene una hoja llamada «Organización». Usa la plantilla vacía de arriba.")
        return
    except Exception as e:  # noqa: BLE001
        st.error(f"No se pudo leer el archivo: {e}")
        return
    if not filas:
        st.warning("No se encontraron actores. Revisa que los datos empiecen en la fila 8 de la hoja «Organización» "
                   "y que la columna *Nombre Organización* esté llena.")
        return

    nuevas, actualizaciones, sin_cambios, repetidas = cruzar_carga(filas, leer(TAB_SOLICITUDES))
    for f_ in nuevas:
        if not f_["fecha_solicitud"]:
            f_["fecha_solicitud"] = f_["fecha_actualizacion"] = ahora()

    modo = st.radio("¿Qué hacer con los actores que ya existen en el sistema?",
                    ["Omitirlos (solo agregar los nuevos)", "Actualizar sus datos con los del archivo"],
                    horizontal=True, key="modo_carga")
    actualizar = modo.startswith("Actualizar")

    c = st.columns(4)
    c[0].metric("Actores en el archivo", len(filas))
    c[1].metric("Nuevos para cargar", len(nuevas))
    c[2].metric("Ya existen con datos distintos", len(actualizaciones))
    c[3].metric("Ya existen sin cambios", len(sin_cambios) + len(repetidas))
    cols = ["nombre_organizacion", "tipo_identificacion", "identificacion", "pais", "estado", "solicitante"]
    if nuevas:
        st.subheader(f"Nuevos que se cargarán ({len(nuevas)})")
        tabla(pd.DataFrame(nuevas)[cols])
    if actualizaciones:
        st.subheader(f"Datos que cambiarían en actores existentes ({len(actualizaciones)})")
        if actualizar:
            st.caption("Revisa cada cambio antes de guardar. Solo se cambian los datos que vienen llenos en el "
                       "archivo; una celda vacía no borra nada. El estado y el avance de cada solicitud no cambian.")
        else:
            st.caption("No se cambiarán: elige «Actualizar sus datos con los del archivo» si quieres aplicarlos.")
        tabla(cambios_de_carga(actualizaciones))
        creados = [a_ for a_ in actualizaciones if a_["estado"] in (E_CREADO, E_PEND_CICLOPE)]
        if actualizar and creados:
            st.warning(f"{len(creados)} de estos actores ya están creados en Hermes o Cíclope. La carga cambia los "
                       "datos en este sistema; en Hermes o Cíclope hay que actualizarlos allá.")
    if sin_cambios or repetidas:
        with st.expander(f"Ya existen y no cambian ({len(sin_cambios) + len(repetidas)})"):
            tabla(pd.DataFrame(sin_cambios + repetidas)[cols])

    n_act = len(actualizaciones) if actualizar else 0
    if not nuevas and not n_act:
        st.info("No hay nada para cargar ni actualizar con este archivo.")
        return
    partes = ([f"cargar {len(nuevas)} nuevo(s)"] if nuevas else []) + ([f"actualizar {n_act}"] if n_act else [])
    if st.button(" y ".join(partes).capitalize(), type="primary"):
        try:
            with st.spinner("Guardando…"):
                ts = ahora()
                if nuevas:
                    store.append(TAB_SOLICITUDES, nuevas)
                    store.append(TAB_HISTORIAL, [_hist(f_["radicado"], f_["lote"], USUARIO["nombre"], "Carga masiva",
                                                       "", f_["estado"], archivo.name) for f_ in nuevas])
                if n_act:
                    store.update_many(TAB_SOLICITUDES, "radicado", {
                        a_["radicado"]: {**{k: v[1] for k, v in a_["cambios"].items()}, "fecha_actualizacion": ts}
                        for a_ in actualizaciones})
                    store.append(TAB_HISTORIAL, [_hist(
                        a_["radicado"], a_["lote"], USUARIO["nombre"], "Actualizado por carga masiva", a_["estado"],
                        a_["estado"], f"{archivo.name}: " + "; ".join(
                            f"{CAMPOS_ACTUALIZABLES[k]}: «{v[0] or '—'}» → «{v[1]}»" for k, v in a_["cambios"].items()))
                        for a_ in actualizaciones])
        except Exception as e:  # noqa: BLE001
            refrescar()
            st.error("No se pudo terminar de guardar porque la hoja de Google no respondió. Vuelve a subir el "
                     "archivo: lo que ya quedó guardado aparecerá como existente y no se duplica.")
            with st.expander("Detalle técnico"):
                st.code(f"{type(e).__name__}: {e}")
            return
        bit.registrar(store, USUARIO["usuario"], bit.CARGA_MASIVA,
                      f"{archivo.name}: {len(nuevas)} nuevo(s), {n_act} actualizado(s)")
        refrescar()
        st.success("Listo: " + " y ".join(
            ([f"se cargaron {len(nuevas)} actores nuevos (lote {nuevas[0]['lote']})"] if nuevas else [])
            + ([f"se actualizaron {n_act} actores existentes"] if n_act else [])) + ".")


def pagina_usuarios():
    encabezado("Usuarios y permisos", "Quién puede entrar al sistema y qué puede hacer cada persona.")
    u = leer(TAB_USUARIOS)

    pendientes = usuarios_con_correo(u)
    if not pendientes.empty:
        st.warning(f"{len(pendientes)} usuario(s) creados con la versión anterior todavía tienen un correo guardado. "
                   "Se borra solo cuando la persona ingresa. Para borrarlos ya, usa el botón: a esas personas se les "
                   "asigna una contraseña temporal que debes entregarles.")
        if st.button("Borrar correos guardados ahora"):
            temporales = borrar_correos_pendientes(store, u, SAL)
            bit.registrar(store, USUARIO["usuario"], bit.CORREOS_BORRADOS, f"{len(temporales)} usuario(s)")
            refrescar()
            st.success("Correos borrados. Entrega a cada persona su usuario y su contraseña temporal "
                       "(se muestran una sola vez):")
            st.dataframe(pd.DataFrame(temporales), hide_index=True, use_container_width=True)

    vista = u[[c for c in ["usuario", "nombre", "roles", "activo", "debe_cambiar", "bloqueado_hasta",
                           "ultimo_ingreso"] if c in u.columns]]
    tabla(vista, column_config={"debe_cambiar": "Debe cambiar contraseña", "bloqueado_hasta": "Bloqueado hasta",
                                "ultimo_ingreso": "Último ingreso"})

    t1, t2 = st.tabs(["Nuevo usuario", "Editar o restablecer contraseña"])
    with t1:
        with st.form("nuevo_u", clear_on_submit=True):
            c1, c2 = st.columns(2)
            usuario = c1.text_input("Nombre de usuario *", placeholder="Por ejemplo: vguzman",
                                    help="Con él ingresa la persona. Letras minúsculas, números, punto o guion.")
            nombre = c2.text_input("Nombre completo *", help="Igual que en la plantilla, para ligar su histórico.")
            roles = st.multiselect("Roles", ROLES, default=["solicitante"], format_func=ROLES_ETIQUETA.get)
            if st.form_submit_button("Crear usuario", type="primary"):
                existentes = set(u["usuario"].fillna("").str.lower()) if "usuario" in u else set()
                if error_usuario(usuario):
                    st.error(error_usuario(usuario))
                elif not nombre.strip():
                    st.error("Escribe el nombre completo.")
                elif normalizar_usuario(usuario) in existentes:
                    st.error("Ese nombre de usuario ya existe.")
                else:
                    temporal = nuevo_usuario(store, usuario, nombre, roles, SAL)
                    bit.registrar(store, USUARIO["usuario"], bit.USUARIO_CREADO,
                                  f"{normalizar_usuario(usuario)} con roles: {';'.join(roles)}")
                    refrescar()
                    st.success(f"Usuario **{normalizar_usuario(usuario)}** creado. Contraseña temporal "
                               "(se muestra una sola vez):")
                    st.code(temporal, language=None)
                    st.caption("Entrégasela por un canal privado. Al entrar por primera vez deberá crear su propia contraseña.")
    with t2:
        lista = u[u["usuario"].fillna("") != ""] if "usuario" in u else u.iloc[0:0]
        if lista.empty:
            return
        usuario = st.selectbox("Usuario", lista["usuario"].tolist(),
                               format_func=lambda x: f"{lista.loc[lista['usuario'] == x, 'nombre'].iloc[0]} ({x})")
        actual = lista[lista["usuario"] == usuario].iloc[0]
        roles_act = [r for r in str(actual["roles"]).split(";") if r in ROLES]
        with st.form("edit_u"):
            roles = st.multiselect("Roles", ROLES, default=roles_act, format_func=ROLES_ETIQUETA.get)
            activo = st.selectbox("Activo", ["SI", "NO"], index=0 if actual["activo"] == "SI" else 1)
            if st.form_submit_button("Guardar cambios"):
                store.update(TAB_USUARIOS, "usuario", usuario, {"roles": ";".join(roles), "activo": activo})
                bit.registrar(store, USUARIO["usuario"], bit.USUARIO_MODIFICADO,
                              f"{usuario}: roles «{actual['roles']}» → «{';'.join(roles)}»; "
                              f"activo {actual['activo']} → {activo}")
                refrescar()
                st.success("Guardado.")
                st.rerun()
        if actual.get("bloqueado_hasta"):
            st.warning(f"Este usuario está bloqueado hasta {actual['bloqueado_hasta']} por intentos fallidos. "
                       "Restablecer la contraseña también lo desbloquea.")
        if st.button("Restablecer contraseña de este usuario"):
            temporal = restablecer_clave(store, usuario, SAL)
            bit.registrar(store, USUARIO["usuario"], bit.CLAVE_RESTABLECIDA, f"Usuario {usuario}")
            refrescar()
            st.success("Contraseña temporal (se muestra una sola vez):")
            st.code(temporal, language=None)
            st.caption("Entrégasela por un canal privado. Al entrar deberá crear una nueva.")


def respaldo_zip() -> bytes:
    """Copia completa de la hoja (todas las pestañas) en un .zip de CSV. Las contraseñas cifradas no se incluyen."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for tab in TABS:
            df = store.read(tab)
            if tab == TAB_USUARIOS:
                df = df.drop(columns=["pin_hash", "correo"], errors="ignore")
            z.writestr(f"{tab}.csv", df_seguro(df).to_csv(index=False).encode("utf-8-sig"))
        z.writestr("LEAME.txt", (f"Respaldo del sistema Creación de Actores ({VERSION_SISTEMA})\n"
                                 f"Generado: {ahora()} por {USUARIO['usuario']}\n"
                                 "Contiene una copia de cada pestaña de la hoja de Google en formato CSV.\n"
                                 "No contiene contraseñas. Guárdelo en una ubicación institucional con acceso "
                                 "restringido y aplique la política de retención de la entidad.\n").encode("utf-8"))
    return buf.getvalue()


def pagina_auditoria():
    encabezado("Auditoría y respaldo", "Registro de seguridad del sistema y copia completa de la información.")
    t1, t2 = st.tabs(["Bitácora de seguridad", "Respaldo de la información"])
    with t1:
        st.caption("Cada ingreso, intento fallido, bloqueo, cierre de sesión, cambio de contraseña, gestión de "
                   "usuarios, carga masiva y descarga de datos queda aquí con fecha y usuario. El sistema solo agrega "
                   "filas: no las edita ni las borra. Los cambios a cada solicitud siguen en su Historial.")
        b = store.read(TAB_BITACORA)
        if b.empty:
            st.info("Todavía no hay eventos registrados.")
        else:
            b = b.sort_values("fecha", ascending=False)
            c1, c2, c3 = st.columns(3)
            eventos = c1.multiselect("Evento", sorted(b["evento"].dropna().unique()))
            usuarios_b = c2.multiselect("Usuario", sorted(b["usuario"].dropna().unique()))
            solo_rech = c3.toggle("Solo rechazados", help="Intentos fallidos, bloqueos y acciones no permitidas.")
            if eventos:
                b = b[b["evento"].isin(eventos)]
            if usuarios_b:
                b = b[b["usuario"].isin(usuarios_b)]
            if solo_rech:
                b = b[b["resultado"] != "OK"]
            m = st.columns(3)
            m[0].metric("Eventos", len(b))
            m[1].metric("Ingresos fallidos", int((b["evento"] == bit.INGRESO_FALLIDO).sum()))
            m[2].metric("Bloqueos", int((b["evento"] == bit.BLOQUEO).sum()))
            tabla(b[["fecha", "usuario", "evento", "detalle", "resultado"]])
            st.download_button(f"Descargar bitácora en CSV ({len(b)} filas)",
                               df_seguro(b).to_csv(index=False).encode("utf-8-sig"),
                               file_name=f"bitacora_{datetime.now():%Y%m%d}.csv",
                               on_click=registrar_descarga, args=(f"Bitácora en CSV ({len(b)} filas)",))
    with t2:
        st.caption("Descarga una copia de todas las pestañas de la hoja (solicitudes, historial, usuarios sin "
                   "contraseñas, avisos, borradores y bitácora). Guárdala en una carpeta institucional con acceso "
                   "restringido, según la política de copias de respaldo de la entidad.")
        if st.button("Preparar respaldo", icon=":material/backup:"):
            st.session_state.respaldo = respaldo_zip()
        if st.session_state.get("respaldo"):
            st.download_button("Descargar respaldo (.zip)", st.session_state.respaldo, type="primary",
                               file_name=f"respaldo_creacion_actores_{datetime.now():%Y%m%d_%H%M}.zip",
                               on_click=lambda: (bit.registrar(store, USUARIO["usuario"], bit.RESPALDO,
                                                               "Todas las pestañas"),
                                                 st.session_state.pop("respaldo", None)))


# ---------------------------------------------------------------------------
# Avisos dentro de la app (reemplazan los correos)
# ---------------------------------------------------------------------------
def mis_avisos() -> pd.DataFrame:
    n = leer(TAB_NOTIFICACIONES)
    if n.empty or "usuario_destino" not in n:
        return n.iloc[0:0]
    return n[n["usuario_destino"].fillna("").str.lower() == USUARIO["usuario"]].sort_values("fecha", ascending=False)


def resumen_bandeja(df: pd.DataFrame, rol: str):
    """Detalle de lo que espera en una bandeja: estados, atrasos y correcciones con sus cambios."""
    es_h = rol == ROL_HERMES
    cola = cola_rol(df, rol).copy()
    corr = df[df.get("correccion_estado", pd.Series("", index=df.index)) == (C_PEND_HERMES if es_h else C_PEND_CICLOPE)]
    nombre = "Hermes" if es_h else "Cíclope"
    with st.container(border=True):
        c1, c2 = st.columns([3, 1])
        c1.markdown(f"#### Bandeja de {nombre}")
        if PAGINAS.get(rol) is not None:
            with c2:
                st.page_link(PAGINAS[rol], label=f"Ir a la bandeja de {nombre}", icon=":material/arrow_forward:")
        cola["dias"] = dias_sin_movimiento(cola) if not cola.empty else []
        atrasadas = int((cola["dias"] > DIAS_ALERTA).sum()) if not cola.empty else 0
        m = st.columns(3)
        m[0].metric("Solicitudes pendientes", len(cola))
        m[1].metric(f"Con más de {DIAS_ALERTA} días", atrasadas)
        m[2].metric("Correcciones por aplicar", len(corr))
        if not cola.empty:
            st.markdown("**Pendientes por estado:** " + " · ".join(
                f"{e}: {n}" for e, n in cola["estado"].value_counts().items()))
            if atrasadas:
                viejas = cola[cola["dias"] > DIAS_ALERTA].sort_values("dias", ascending=False).head(10)
                st.markdown("**Las más atrasadas:**")
                st.dataframe(viejas[["radicado", "nombre_organizacion", "estado", "solicitante", "dias"]].rename(
                    columns={"radicado": "Radicado", "nombre_organizacion": "Actor", "estado": "Estado",
                             "solicitante": "Solicitante", "dias": "Días sin movimiento"}),
                    hide_index=True, use_container_width=True)
        if not corr.empty:
            st.markdown("**Correcciones por aplicar:**")
            for _, r in corr.iterrows():
                cambios = "".join(f"<li>{html.escape(CAMPOS.get(k, k))}: «{html.escape(a or '—')}» → "
                                  f"<b>«{html.escape(b or '—')}»</b></li>" for k, (a, b) in leer_diff(r.to_dict()).items())
                st.markdown(
                    f"<div style='border:1px solid #DCE1E8;border-left:4px solid #1F4E8C;border-radius:6px;"
                    f"padding:10px 14px;margin-bottom:8px'><div style='font-weight:600'>"
                    f"{html.escape(str(r['nombre_organizacion']))}</div><div style='font-size:.85rem;color:#5A6473'>"
                    f"Radicado {html.escape(str(r['radicado']))} · pedida por {html.escape(str(r.get('solicitante', '')))}"
                    f" el {html.escape(str(r.get('correccion_fecha', ''))[:16])}</div>"
                    f"<div style='font-size:.9rem;margin-top:4px'>Motivo: {html.escape(str(r.get('correccion_motivo', '')))}"
                    f"</div><ul style='font-size:.9rem;margin:4px 0 0 0'>{cambios}</ul></div>", unsafe_allow_html=True)
        elif cola.empty:
            st.caption("No hay nada pendiente.")


def pagina_avisos():
    encabezado("Avisos", "Novedades de tus solicitudes y tareas pendientes. Reemplazan los correos electrónicos.")
    df = leer(TAB_SOLICITUDES)
    if ROL_HERMES in ROLES_U:
        resumen_bandeja(df, ROL_HERMES)
    if ROL_CICLOPE in ROLES_U:
        resumen_bandeja(df, ROL_CICLOPE)
    if ROL_TI in ROLES_U:
        pend = cola_rol(df, ROL_TI)
        with st.container(border=True):
            c1, c2 = st.columns([3, 1])
            c1.markdown("#### Bandeja de Designación APC")
            if PAGINAS.get(ROL_TI) is not None:
                with c2:
                    st.page_link(PAGINAS[ROL_TI], label="Ir a la Bandeja de Designación APC", icon=":material/arrow_forward:")
            st.metric("Actores Designado esperando el registro del Itop", len(pend))
    st.markdown("#### Tus avisos")

    av = mis_avisos()
    if av.empty:
        st.caption("No tienes avisos.")
        return
    nuevos = av[av["leido"].fillna("NO").str.upper() != "SI"]
    c1, c2 = st.columns([3, 1])
    c1.markdown(f"**{len(nuevos)} aviso(s) sin leer** de {len(av)} en total.")
    if len(nuevos) and c2.button("Marcar todos como leídos", use_container_width=True):
        store.update_many(TAB_NOTIFICACIONES, "id", {i_: {"leido": "SI", "fecha_lectura": ahora()} for i_ in nuevos["id"]})
        refrescar()
        st.rerun()
    for _, a in av.head(100).iterrows():
        nuevo = str(a.get("leido", "NO")).upper() != "SI"
        borde = "#1F4E8C" if nuevo else "#DCE1E8"
        st.markdown(
            f"<div style='border:1px solid #DCE1E8;border-left:4px solid {borde};border-radius:6px;padding:10px 14px;"
            f"margin-bottom:8px'><div style='font-weight:600'>{html.escape(str(a['tipo']))} · "
            f"{html.escape(str(a['nombre_organizacion']))}</div>"
            f"<div style='font-size:.9rem;margin:4px 0'>{html.escape(str(a['mensaje']))}</div>"
            f"<div style='font-size:.8rem;color:#5A6473'>{html.escape(str(a['fecha'])[:16])} · radicado "
            f"{html.escape(str(a['radicado']))}{' · nuevo' if nuevo else ''}</div></div>", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Navegación
# ---------------------------------------------------------------------------
def bandeja_hermes():
    pagina_bandeja(ROL_HERMES)


def bandeja_ciclope():
    pagina_bandeja(ROL_CICLOPE)


secciones = {"Solicitudes": [
    st.Page(pagina_nueva, title="Nueva solicitud", icon=":material/add_circle:", url_path="nueva", default=True),
    st.Page(pagina_mis, title="Mis solicitudes", icon=":material/assignment:", url_path="mis-solicitudes"),
]}
_sin_leer = int((mis_avisos()["leido"].fillna("NO").str.upper() != "SI").sum()) if not mis_avisos().empty else 0
secciones["Solicitudes"].append(st.Page(pagina_avisos, title=f"Avisos ({_sin_leer})" if _sin_leer else "Avisos",
                                        icon=":material/notifications:", url_path="avisos"))
gestion = []
PAGINAS = {}
if ROL_HERMES in ROLES_U:
    PAGINAS[ROL_HERMES] = st.Page(bandeja_hermes, title="Bandeja de Hermes", icon=":material/inbox:", url_path="hermes")
    gestion.append(PAGINAS[ROL_HERMES])
if ROL_CICLOPE in ROLES_U:
    PAGINAS[ROL_CICLOPE] = st.Page(bandeja_ciclope, title="Bandeja de Cíclope", icon=":material/inbox:", url_path="ciclope")
    gestion.append(PAGINAS[ROL_CICLOPE])
if ROL_TI in ROLES_U:
    PAGINAS[ROL_TI] = st.Page(pagina_bandeja_ti, title="Bandeja de Designación APC", icon=":material/badge:", url_path="ti")
    gestion.append(PAGINAS[ROL_TI])
if ROLES_U & {ROL_HERMES, ROL_CICLOPE, ROL_TI, ROL_ADMIN}:
    gestion.append(st.Page(pagina_consulta, title="Consulta general", icon=":material/table_view:", url_path="consulta"))
if gestion:
    secciones["Gestión"] = gestion
if ROL_ADMIN in ROLES_U:
    secciones["Administración"] = [
        st.Page(pagina_usuarios, title="Usuarios", icon=":material/group:", url_path="usuarios"),
        st.Page(pagina_carga_masiva, title="Carga masiva", icon=":material/upload_file:", url_path="carga-masiva"),
        st.Page(pagina_auditoria, title="Auditoría y respaldo", icon=":material/verified_user:", url_path="auditoria"),
    ]

def sin_acceso():
    encabezado("Esta sección no está disponible para tu usuario")
    st.info("Puede pasar si cambiaron tus roles o si abriste un enlace de otra sección. Elige una opción del menú "
            "de la izquierda.", icon=":material/lock:")


# Las secciones a las que este usuario no tiene acceso quedan ocultas: si alguien recarga o abre su dirección,
# ve un aviso claro en lugar de «Page not found».
_visibles = {pg.url_path for lista in secciones.values() for pg in lista} | {"nueva"}  # la principal no muestra su ruta
secciones.setdefault("Solicitudes", [])
secciones["Solicitudes"] += [st.Page(sin_acceso, title="Sin acceso", url_path=r, visibility="hidden")
                             for r in RUTAS if r not in _visibles]
nav = st.navigation(secciones, position="sidebar")

with st.sidebar:
    st.markdown(f"<div class='usuario-bloque'><div class='nom'>{html.escape(USUARIO['nombre'])}</div>"
                f"<div class='cor'>Usuario: {html.escape(USUARIO['usuario'])}</div>"
                f"<div class='rol'>{html.escape(', '.join(ROLES_ETIQUETA[r] for r in ROLES if r in ROLES_U))}</div></div>",
                unsafe_allow_html=True)
    if st.button("Actualizar datos", use_container_width=True, icon=":material/refresh:",
                 help="Vuelve a leer la hoja de Google para traer lo que otras personas hayan registrado o cambiado."):
        refrescar()
        st.session_state.aviso_actualizado = True
        st.rerun()
    if st.session_state.pop("aviso_actualizado", None):
        st.toast("Datos actualizados desde la hoja de Google.", icon=":material/check_circle:")
    with st.expander("Cambiar mi contraseña"):
        with st.form("pin", clear_on_submit=True):
            p0 = st.text_input("Contraseña actual", type="password")
            p1 = st.text_input("Nueva contraseña", type="password", help=AYUDA_CLAVE)
            p2 = st.text_input("Repite la nueva", type="password")
            if st.form_submit_button("Cambiar contraseña"):
                err = [] if verificar_clave(store.read(TAB_USUARIOS), USUARIO["usuario"], p0, SAL) else [
                    "La contraseña actual no es correcta."]
                if err:
                    bit.registrar(store, USUARIO["usuario"], bit.CAMBIO_CLAVE, "Contraseña actual incorrecta",
                                  "Rechazado")
                err += errores_clave(p1, USUARIO["usuario"])
                if p1 != p2:
                    err.append("Las dos contraseñas nuevas no coinciden.")
                if err:
                    st.error("\n".join(f"- {e}" for e in err))
                else:
                    cambiar_clave(store, USUARIO["usuario"], p1, SAL)
                    bit.registrar(store, USUARIO["usuario"], bit.CAMBIO_CLAVE, "Desde el menú lateral")
                    st.session_state.ficha_ts = 0  # la ficha anterior deja de servir: se crea una nueva
                    refrescar()
                    st.success("Contraseña cambiada.")
    if st.button("Cerrar sesión", use_container_width=True, icon=":material/logout:"):
        cerrar_sesion()
    st.caption(f"Creación de Actores · {VERSION_SISTEMA}")

nav.run()
