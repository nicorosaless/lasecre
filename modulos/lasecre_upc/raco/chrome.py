"""El Chrome de la secre con las páginas de la UPC: leer y navegar solo por
sus destinos (`destinos`), y los gestos del login de la UPC y de Google con
la cuenta de la UPC (de `acceso.HeliumMac`). Lo genérico del CDP es del núcleo
(`lasecre.chrome.ChromeLocal`)."""
from __future__ import annotations

from lasecre.chrome import REGISTRO_PESTANA, AccesoError, ChromeLocal
from lasecre_upc.raco.acceso import HeliumMac

INICIO = "https://raco.fib.upc.edu"


class ChromeUpc(ChromeLocal, HeliumMac):
    """ChromeLocal primero: sus `abrir`, `js`, `ir` y `accionar` van por CDP;
    `leer`, `navegar`, `estado` y los `introducir_*` son los de las páginas de la UPC."""

    def __init__(self, raiz=None, registro=REGISTRO_PESTANA, inicio=INICIO):
        ChromeLocal.__init__(self, raiz, registro=registro, inicio=inicio)

    def capturar(self):
        if not self.leer().get("ok"):  # Exige una página permitida, nunca login ni QR.
            raise AccesoError("La pestaña no tiene una página que se pueda capturar")
        return self.png()


ChromeUbuntu = ChromeUpc  # el nombre de antes, para las ramas que aún lo usan
