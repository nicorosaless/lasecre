"""Memoria de acciones semánticas para sesiones públicas de lectura."""

import hashlib
import re
import unicodedata


def normalizar(s):
    return " ".join(unicodedata.normalize("NFC", s).casefold().split())


def firma(s):
    return hashlib.sha256(normalizar(s).encode()).hexdigest()


def resolver(controles, referencia):
    clave = normalizar(referencia)
    if re.fullmatch(r"#?\d+", clave):
        i = int(clave.lstrip("#")) - 1
        if not 0 <= i < len(controles):
            return None
        clave = normalizar(controles[i])
    if not clave:
        return None
    iguales = [c for c in controles if normalizar(c) == clave]
    candidatos = iguales or [c for c in controles if clave in normalizar(c)]
    return candidatos[0] if len(candidatos) == 1 else None


def recordar(vista, control, texto=""):
    """Solo para texto público ya validado. No almacena capturas ni el cuerpo de página."""
    return {
        "pagina": vista["pagina"],
        "modal": vista["modal"],
        "firma": firma(control),
        "texto": texto,
    }


def recuperar(vista, paso):
    if (
        vista.get("fin")
        or vista["pagina"] != paso["pagina"]
        or vista["modal"] != paso["modal"]
    ):
        return None
    candidatos = [c for c in vista["controles"] if firma(c) == paso["firma"]]
    return candidatos[0] if len(candidatos) == 1 else None


def punto_de_decision(control):
    """No reutilizar decisiones de una lista, importes, horas o acciones sensibles."""
    return bool(
        re.search(
            r"^listitem\b|[€$£¥]|\b\d{1,2}:\d{2}\b|\b(?:USD|EUR|GBP|pagar|comprar|enviar|eliminar|firmar|reservar|confirmar|publicar|submit|send|delete|pay|book|order|accept|autorizar)\b",
            control,
            re.IGNORECASE,
        )
    )


def almacen_rutina(raiz, usuario: str, encargo: str):
    """Clave privada de una rutina en la raíz de estado del perfil activo.

    El usuario procede del contexto autenticado del llamante, nunca de la página.
    El encargo debe incluir los parámetros estables del trabajo.
    """
    import json
    from pathlib import Path

    if not usuario.strip() or not encargo.strip():
        raise ValueError("Se necesita un usuario y un encargo")
    datos = json.dumps([usuario, encargo], ensure_ascii=False).encode()
    return Path(raiz) / "recorridos" / (hashlib.sha256(datos).hexdigest() + ".json")


def documentos_lote(inventario, autorizados, limite=8):
    """Nombres únicos en un editor aislado. El llamante delimita los documentos."""
    from collections import Counter

    coincidencias = Counter(normalizar(n) for n in inventario)
    seleccion = [
        n
        for n in inventario
        if n in autorizados
        and coincidencias[normalizar(n)] == 1
        and re.fullmatch(r"[\w .()-]+\.txt", n)
        and n.isprintable()
    ]
    return seleccion if len(seleccion) <= limite else []
