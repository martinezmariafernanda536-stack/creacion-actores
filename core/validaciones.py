"""Validaciones de campos, normalización y detección de duplicados."""
from __future__ import annotations

import re
import unicodedata

import pandas as pd
from rapidfuzz import fuzz, process
from unidecode import unidecode

from .config import (
    E_ANULADA, NO_APLICA, PAIS_COLOMBIA, TI_DESIGNADO, TI_NIT, TO_COLOMBIANA,
    TO_EXT_DOMICILIADA, TO_EXT_NO_DOMICILIADA,
)

PESOS_DIAN = [3, 7, 13, 17, 19, 23, 29, 37, 41, 43, 47, 53, 59, 67, 71]
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def solo_digitos(v: str) -> str:
    return re.sub(r"\D", "", str(v or ""))


def digito_verificacion(nit_base: str) -> int:
    """Dígito de verificación del NIT según el algoritmo de la DIAN."""
    nit_base = solo_digitos(nit_base)
    total = sum(int(d) * PESOS_DIAN[i] for i, d in enumerate(reversed(nit_base)))
    r = total % 11
    return r if r in (0, 1) else 11 - r


def validar_nit(nit: str) -> str | None:
    """Devuelve un mensaje de error o None si el NIT es válido (10 dígitos con DV)."""
    d = solo_digitos(nit)
    if len(d) != 10:
        if len(d) == 9:
            return ("Falta el dígito de verificación: el NIT debe tener 10 dígitos (los 9 del número más el "
                    "dígito de verificación). Búscalo en el RUT o en el RUES.")
        return "El NIT debe tener 10 dígitos (9 del número + dígito de verificación)."
    base, dv = d[:9], int(d[9])
    if dv != digito_verificacion(base):
        return "El dígito de verificación no es correcto. Revisa el NIT en el RUT o en el RUES."
    return None


# Caracteres que llegan al copiar y pegar desde Word, PDF, páginas web o correos
_INVISIBLES = re.compile("[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\ufffc\ufffd]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_EQUIVALENTES = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u2032": "'", "`": "'", "\u00b4": "'",
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u00ab": '"', "\u00bb": '"',
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2015": "-", "\u2212": "-",
    "\u2022": " ", "\u25cf": " ", "\u25aa": " ", "\u2026": "...",
})


def limpiar_texto(v: str) -> str:
    """Texto limpio: sin caracteres invisibles ni de control, espacios normales y comillas y guiones simples.

    Se aplica a todo lo que se guarda desde el formulario, para que lo copiado y pegado llegue limpio a las
    bandejas. Las tildes y la ñ se conservan.
    """
    # _x000D_ es como Excel guarda un salto de línea (retorno de carro) dentro de una celda
    t = re.sub(r"_x000[DdAa]_", " ", str(v or ""))
    t = unicodedata.normalize("NFKC", t)          # letras "raras" (de ancho completo, ligaduras) a su forma normal
    t = _INVISIBLES.sub("", t)
    t = _CONTROL.sub(" ", t)
    t = t.translate(_EQUIVALENTES)
    return re.sub(r"\s+", " ", t).strip()


def normalizar_nombre(nombre: str) -> str:
    """Para comparar nombres: sin tildes, mayúsculas, sin puntuación ni palabras genéricas."""
    s = unidecode(limpiar_texto(nombre)).upper()
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    genericas = {"LA", "EL", "DE", "DEL", "LOS", "LAS", "Y", "E", "EN", "PARA", "POR", "S", "A", "SA", "SAS",
                 "LTDA", "LIMITADA", "INC", "LLC", "LTD", "CORP", "CO", "GMBH", "EV", "AG", "SL", "SRL", "SPA",
                 "BV", "NV", "PLC", "ESP", "EU", "THE", "OF", "AND", "FOR", "DES", "DU", "UND", "DER", "DIE"}
    tokens = [t for t in s.split() if t not in genericas]
    return " ".join(tokens)


def parecido_nombres(a: str, b: str, **_) -> float:
    """Qué tan parecidos son dos nombres ya normalizados (0 a 100).

    Toma lo mejor de tres comparaciones:
    - las mismas palabras en otro orden o con letras cambiadas («Paz Viva Fundacion» / «Fundacion Paz Vida»);
    - los nombres pegados, sin espacios («GlobalGreen» / «Global Green»);
    - un nombre contenido en el otro («Paz Viva» / «Fundacion Paz Viva Colombia»), solo si comparten al menos
      dos palabras con contenido, para no marcar como parecidos nombres que solo comparten «Fondo» o «Asociacion».
    """
    if not a or not b:
        return 0.0
    puntaje = max(fuzz.token_sort_ratio(a, b), fuzz.ratio(a.replace(" ", ""), b.replace(" ", "")))
    comunes = set(a.split()) & set(b.split())
    if len(comunes) >= 2 and len("".join(comunes)) >= 6:
        puntaje = max(puntaje, fuzz.token_set_ratio(a, b) * 0.95)
    return puntaje


def quitar_tildes(texto: str) -> str:
    """Quita tildes y diéresis (á→a, ü→u). La ñ se conserva porque es una letra, no una tilde."""
    salida, previo = [], ""
    for c in unicodedata.normalize("NFD", str(texto or "")):
        if unicodedata.combining(c) and not (c == "\u0303" and previo in "nN"):
            continue
        salida.append(c)
        previo = c
    return unicodedata.normalize("NFC", "".join(salida))


def texto_libre(v: str) -> str:
    """Texto escrito por el solicitante, listo para guardar: limpio y sin tildes."""
    return quitar_tildes(limpiar_texto(v))


def clave_identificacion(tipo: str, ident: str) -> str:
    """Clave para comparar identificaciones; en NIT ignora el dígito de verificación."""
    d = solo_digitos(ident) if tipo == TI_NIT else re.sub(r"[^A-Za-z0-9]", "", str(ident or "")).upper()
    if tipo == TI_NIT and len(d) == 10:
        d = d[:9]
    return d


TELEFONO_APC = "6016012424"  # conmutador de APC-Colombia: (+57) 601 601 2424
RUTAS_INTERNAS = re.compile(r"sharepoint|onedrive|teams\.microsoft|\\\\|[a-z]:\\|intranet|apccolombia\.sharepoint|"
                            r"orfeo|\.(xlsx?|docx?|pptx?|msg|pst)(\b|$)", re.IGNORECASE)


def caracteres_no_validos(v: str, solo_numeros: bool = False) -> bool:
    """True si el texto trae algo distinto de letras y números (o de números, si solo_numeros)."""
    t = limpiar_texto(v).replace(" ", "")
    return bool(t) and bool(re.search(r"[^0-9]" if solo_numeros else r"[^A-Za-z0-9]", t))


def fuente_interna(v: str) -> bool:
    """True si la fuente parece un archivo o una ruta interna (SharePoint, OneDrive, carpetas, Excel…)."""
    return bool(RUTAS_INTERNAS.search(limpiar_texto(v)))


def normalizar_identificacion(tipo: str, v: str) -> str:
    """NIT: solo dígitos. NIE/NIF: sin espacios, puntos ni guiones, en mayúsculas. Designado: vacío."""
    if tipo == TI_DESIGNADO:
        return ""
    if tipo == TI_NIT:
        return solo_digitos(v)
    return re.sub(r"[\s.\-_/]", "", limpiar_texto(v)).upper()


def regla_tipo_identificacion(tipo_org: str, tipo_id: str) -> str | None:
    """Coherencia entre el tipo de organización y el tipo de identificación."""
    if not tipo_org or not tipo_id:
        return None
    if tipo_org in (TO_COLOMBIANA, TO_EXT_DOMICILIADA) and tipo_id not in (TI_NIT, TI_DESIGNADO):
        quien = "colombiana" if tipo_org == TO_COLOMBIANA else "extranjera domiciliada en Colombia"
        return (f"Una organización {quien} se identifica con NIT. Si aún no tiene NIT, elige "
                f"«{TI_DESIGNADO}». NIE y NIF son solo para organizaciones extranjeras no domiciliadas.")
    if tipo_org == TO_EXT_NO_DOMICILIADA and tipo_id == TI_NIT:
        return ("Si la organización tiene NIT colombiano, está registrada en Colombia: en tipo de organización elige "
                "«Extranjera domiciliada en Colombia». Si no tiene NIT, usa NIE, NIF o Designado APC.")
    return None


def validar_actor(a: dict) -> list[str]:
    """Reglas de la plantilla. Devuelve la lista de errores (vacía si todo está bien)."""
    err = []
    req = {
        "tipo_organizacion": "Tipo de organización", "tipo_entidad": "Tipo de entidad",
        "tipo_identificacion": "Tipo de identificación", "nombre_organizacion": "Nombre de la organización",
        "direccion": "Dirección", "continente": "Continente", "pais": "País",
        "departamento": "Departamento / estado", "municipio": "Municipio / ciudad", "email": "Correo electrónico",
    }
    for k, nombre in req.items():
        if not limpiar_texto(a.get(k)):
            err.append(f"Falta: {nombre}.")

    ti = a.get("tipo_identificacion")
    ident = limpiar_texto(a.get("identificacion"))
    if ti != TI_DESIGNADO and not ident:
        err.append("Falta: Identificación (sin puntos, guiones ni caracteres especiales).")
    elif ti != TI_DESIGNADO and not re.fullmatch(r"[A-Za-z0-9]+", ident):
        err.append("La identificación solo puede tener letras y números, sin puntos, guiones ni caracteres especiales.")
    if ti == TI_NIT and ident:
        e = validar_nit(ident)
        if e:
            err.append(e)
    if ti == TI_DESIGNADO and ident:
        err.append("Con 'Designado APC Colombia - GIT de TI' deja la identificación vacía: la asigna TI.")

    to = a.get("tipo_organizacion")
    pais = a.get("pais")
    regla = regla_tipo_identificacion(to, ti)
    if regla:
        err.append(regla)
    if to in (TO_COLOMBIANA, TO_EXT_DOMICILIADA) and pais and pais != PAIS_COLOMBIA:
        err.append("Una organización colombiana o domiciliada en Colombia debe tener país COLOMBIA.")

    email = limpiar_texto(a.get("email"))
    if email and not EMAIL_RE.match(email):
        err.append("El correo electrónico no tiene un formato válido.")

    fijo, movil = solo_digitos(a.get("telefono_fijo")), solo_digitos(a.get("telefono_movil"))
    sin_tel = (" Si la organización no tiene número de teléfono, escribe el de APC-Colombia: "
               f"{TELEFONO_APC}.")
    if not fijo:
        err.append("Falta: Teléfono fijo (solo números)." + sin_tel)
    if not movil:
        err.append("Falta: Teléfono móvil (solo números)." + sin_tel)
    for nombre, raw, dig in (("fijo", a.get("telefono_fijo"), fijo), ("móvil", a.get("telefono_movil"), movil)):
        if raw and dig and not (7 <= len(dig) <= 15):
            err.append(f"El teléfono {nombre} debe tener entre 7 y 15 dígitos.")
    if pais == PAIS_COLOMBIA and a.get("departamento") == NO_APLICA:
        err.append("Para Colombia selecciona el departamento.")
    return err


def buscar_duplicados(nombre: str, tipo_id: str, ident: str, solicitudes: pd.DataFrame,
                      actores_ciclope: pd.DataFrame | None = None, excluir_radicado: str = "",
                      umbral: int = 85) -> pd.DataFrame:
    """Busca coincidencias exactas de identificación y aproximadas de nombre.

    Devuelve un DataFrame con: fuente, nombre, identificacion, estado, radicado, coincidencia, puntaje.
    """
    filas = []
    clave = clave_identificacion(tipo_id, ident) if ident else ""
    nom = normalizar_nombre(nombre) if nombre else ""

    def revisar(df, fuente, col_nom, col_id, col_tipo=None, col_estado=None, col_rad=None):
        if df is None or df.empty:
            return
        df = df.copy()
        if col_rad and excluir_radicado:
            df = df[df[col_rad] != excluir_radicado]
        if col_estado:
            df = df[df[col_estado] != E_ANULADA]
        if df.empty:
            return
        if clave and len(clave) >= 4:
            tipos = df[col_tipo] if col_tipo else pd.Series([TI_NIT] * len(df), index=df.index)
            claves = [clave_identificacion(t, i) for t, i in zip(tipos, df[col_id])]
            claves_alt = [clave_identificacion("", i) for i in df[col_id]]
            for idx, c, c2 in zip(df.index, claves, claves_alt):
                if c == clave or c2 == clave or (len(c2) == 10 and c2[:9] == clave):
                    filas.append(_fila(df.loc[idx], fuente, col_nom, col_id, col_estado, col_rad,
                                       "Misma identificación", 100))
        if nom and len(nom) >= 3:
            nombres = df[col_nom].map(normalizar_nombre)
            res = process.extract(nom, nombres.to_dict(), scorer=parecido_nombres,
                                  limit=5, score_cutoff=umbral)
            for _, puntaje, idx in res:
                filas.append(_fila(df.loc[idx], fuente, col_nom, col_id, col_estado, col_rad,
                                   "Mismo nombre" if puntaje >= 100 else "Nombre parecido", round(puntaje)))

    revisar(solicitudes, "Solicitudes", "nombre_organizacion", "identificacion",
            "tipo_identificacion", "estado", "radicado")
    revisar(actores_ciclope, "Base CICLOPE", "nombre", "identificacion")
    if not filas:
        return pd.DataFrame(columns=["fuente", "nombre", "identificacion", "estado",
                                     "radicado", "coincidencia", "puntaje"])
    out = pd.DataFrame(filas).sort_values("puntaje", ascending=False)
    return out.drop_duplicates(subset=["fuente", "nombre", "identificacion", "radicado"])


def _fila(r, fuente, col_nom, col_id, col_estado, col_rad, tipo, puntaje):
    return {
        "fuente": fuente, "nombre": r.get(col_nom, ""), "identificacion": r.get(col_id, ""),
        "estado": r.get(col_estado, "") if col_estado else "Registrado",
        "radicado": r.get(col_rad, "") if col_rad else "", "coincidencia": tipo, "puntaje": puntaje,
    }


def correo_valido(email: str) -> bool:
    return bool(EMAIL_RE.match(limpiar_texto(email)))


def correo_en_uso(email: str, solicitudes: pd.DataFrame, excluir_radicado: str = "") -> dict | None:
    """Otro actor (no anulado) que ya tiene este correo, o None."""
    e = limpiar_texto(email).lower()
    if not e or solicitudes.empty or "email" not in solicitudes:
        return None
    otros = solicitudes[(solicitudes["email"].astype(str).str.strip().str.lower() == e)
                        & (solicitudes["estado"] != E_ANULADA) & (solicitudes["radicado"] != excluir_radicado)]
    return otros.iloc[0].to_dict() if not otros.empty else None
