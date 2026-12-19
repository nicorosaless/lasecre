from lasecre_upc.raco.acceso import AccesoRaco
from lasecre.credenciales import Credencial, Credenciales
from lasecre_upc.totp_local import AutenticadorError
from lasecre.dosfa import Codigo


class Login:
    def cargar(self):
        return Credenciales("marta", Credencial("fixture-password"))


class Navegador:
    def __init__(self, *estados):
        self.estados = iter(estados)
        self.login = 0
        self.otp = 0

    def abrir(self):
        pass

    def estado(self):
        return next(self.estados)

    def introducir_login(self, datos):
        assert datos.password.revelar() == "fixture-password"
        self.login += 1

    def introducir_otp(self, codigo):
        self.otp += 1


def test_reutiliza_la_sesion_privada_sin_introducir_password():
    navegador = Navegador({"url": "https://raco.fib.upc.edu/home/portada/marta"})
    resultado = AccesoRaco(navegador, Login(), pausa=lambda: None).asegurar()
    assert resultado["estado"] == "autenticado"
    assert navegador.login == 0


def test_dominio_parecido_no_recibe_credenciales():
    navegador = Navegador({"url": "https://login.upc.edu.evil.test/realms/upc/", "password": True})
    resultado = AccesoRaco(navegador, Login(), pausa=lambda: None).asegurar()
    assert resultado["ok"] is False
    assert navegador.login == 0


def test_password_aceptado_y_2fa_sin_clave_devuelve_intervencion():
    class SinTotp:
        def codigo(self):
            raise AutenticadorError("sin clave")
    navegador = Navegador(
        {"url": "https://login.upc.edu/realms/upc/auth", "password": True},
        {"url": "https://login.upc.edu/realms/upc/auth", "otp": True},
    )
    resultado = AccesoRaco(navegador, Login(), SinTotp(), pausa=lambda: None).asegurar()
    assert resultado["estado"] == "requiere_2fa"
    assert navegador.login == 1
    assert navegador.otp == 0


def test_renueva_login_y_2fa_y_verifica_la_portada_privada():
    class Totp:
        def codigo(self):
            return Codigo("314159")
    navegador = Navegador(
        {"url": "https://login.upc.edu/realms/upc/auth", "password": True},
        {"url": "https://login.upc.edu/realms/upc/auth", "otp": True},
        {"url": "https://raco.fib.upc.edu/home/portada/marta"},
    )
    resultado = AccesoRaco(navegador, Login(), Totp(), pausa=lambda: None).asegurar()
    assert resultado["estado"] == "autenticado"
    assert navegador.login == navegador.otp == 1
    assert "314159" not in str(resultado)


def test_espera_al_cambio_de_autenticador_antes_de_dar_por_enviado_el_codigo():
    class Totp:
        def codigo(self):
            return Codigo("314159")
    class ConSeleccion(Navegador):
        def introducir_otp(self, codigo):
            self.otp += 1
            return self.otp > 1
    navegador = ConSeleccion(
        {"url": "https://login.upc.edu/realms/upc/auth", "otp": True},
        {"url": "https://login.upc.edu/realms/upc/auth", "otp": True},
        {"url": "https://raco.fib.upc.edu/home/portada/marta"},
    )
    resultado = AccesoRaco(navegador, Login(), Totp(), pausa=lambda: None).asegurar()
    assert resultado["estado"] == "autenticado"
    assert navegador.otp == 2


def test_espera_a_que_la_pestana_nueva_cargue_antes_de_validar_el_dominio():
    navegador = Navegador(
        {"url": "about:blank"},
        {"url": "https://raco.fib.upc.edu/home/portada/marta"},
    )
    resultado = AccesoRaco(navegador, Login(), pausa=lambda: None).asegurar()
    assert resultado["estado"] == "autenticado"
    assert navegador.login == navegador.otp == 0


def test_navegar_permite_el_horario_oficial_fuera_de_home(tmp_path, monkeypatch):
    from lasecre_upc.raco.acceso import HeliumMac
    monkeypatch.setattr('lasecre_upc.raco.acceso.time.sleep', lambda _: None)
    class Pagina(HeliumMac):
        def js(self, script):
            return {"ok": True}
        def leer(self):
            return {"ok": True, "titulo": "Horari"}
    assert Pagina(tmp_path).navegar('https://raco.fib.upc.edu/horari.jsp')["ok"] is True


def test_navegar_permite_consultar_practicas_pero_no_entregar(tmp_path, monkeypatch):
    from lasecre_upc.raco.acceso import HeliumMac
    monkeypatch.setattr('lasecre_upc.raco.acceso.time.sleep', lambda _: None)
    class Pagina(HeliumMac):
        def js(self, script):
            return {"ok": True}
        def leer(self):
            return {"ok": True, "titulo": "Pràctiques"}
    pagina = Pagina(tmp_path)
    assert pagina.navegar('https://raco.fib.upc.edu/practiques/llista.jsp?espai=270424')["ok"] is True
    assert pagina.navegar('https://raco.fib.upc.edu/practiques/entregar.jsp?espai=270424')["estado"] == "destino_no_autorizado"
