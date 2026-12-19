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


class Recorrido:
    """Cursor efímero sobre una rutina de consulta validada por el llamante.

    El entorno delimita las acciones sin efectos externos y el ámbito de usuario.
    Si hay varias reparaciones posibles, el modelo vuelve a observar la pantalla.
    """

    def __init__(self, pasos):
        self.pasos = pasos
        self.indice = 0
        self.cambios = []
        self.motivo = ""
        self.automaticos = 0

    def avanzar(self, vista, leer, actuar):
        self.motivo = ""
        while self.indice < len(self.pasos):
            p = self.pasos[self.indice]
            if "local" in p:
                valor = leer(p["local"])
                if not valor:
                    self.motivo = "lectura ausente"
                    break
                if valor != p["lectura"]:
                    self.cambios.append(self.indice)
            else:
                if not vista or vista.get("error") or vista.get("fin"):
                    self.motivo = "sin pantalla activa"
                    break
                control = recuperar(vista, p)
                if not control:
                    self.motivo = "control distinto o ambiguo"
                    break
                if (
                    vista.get("modal")
                    and not control.startswith("button ")
                    or punto_de_decision(control)
                ):
                    self.motivo = "revisar opciones actuales"
                    break
                nueva = actuar(control, p["texto"])
                if not nueva or nueva.get("error") or nueva == vista:
                    self.motivo = "efecto sin verificar"
                    break
                vista = nueva
            self.indice += 1
            self.automaticos += 1
        return vista

    def enlazar(self, antes, control, texto):
        """Reanudar solo si el modelo eligió explícitamente el mismo paso."""
        if self.indice >= len(self.pasos):
            return False
        p = self.pasos[self.indice]
        if "local" in p or texto != p["texto"] or control != recuperar(antes, p):
            self.indice = len(self.pasos)
            return False
        self.indice += 1
        return True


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


class VistaCompacta:
    """Diferencias por referencia estable durante una misma conversación."""

    def __init__(self):
        self.anterior = {}
        self.contexto = None

    def reducir(self, observacion, modal=False, completa=False):
        actual = {}
        for linea in observacion.get("controles", "").splitlines():
            numero, separador, texto = linea.partition(" ")
            if not separador or not re.fullmatch(r"#\d+", numero) or numero in actual:
                self.contexto = None
                return observacion
            actual[numero] = texto
        contexto = (observacion.get("pagina"), modal)
        resultado = {k: v for k, v in observacion.items() if v}
        if (
            not completa
            and not observacion.get("error")
            and not observacion.get("fin")
            and self.contexto == contexto
            and actual
            and self.anterior
        ):
            cambios = [
                f"{i} {t}" for i, t in actual.items() if self.anterior.get(i) != t
            ]
            bajas = [i for i in self.anterior if i not in actual]
            delta = "\n".join(cambios)
            nota = "Solo cambios. Las demás referencias siguen vigentes. 'ver' devuelve todo."
            if bajas:
                nota += " Retiradas: " + " ".join(bajas)
            if len(delta) + len(nota) + 30 < len(observacion["controles"]):
                resultado["controles"] = delta
                resultado["vista"] = nota
        self.anterior = actual
        self.contexto = contexto
        return resultado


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
