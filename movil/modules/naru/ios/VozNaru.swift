import AVFAudio
import UIKit
import WebKit

/// El motor de la llamada de Naru. El audio es el de la web de la voz
/// (`secretaria-upc-voz.service`, Pipecat + SmallWebRTC, `Contrato.urlVoz`), la
/// misma que abría `LlamadaSecre`, pero sin su interfaz: el WKWebView vive
/// detrás de la ventana de la app, sin toques ni VoiceOver, y la pantalla de la
/// llamada la pinta React Native (`src/pantallas/Llamada.tsx`).
///
/// Lo que la web dice de sí misma (fase, micro, nivel y su caja de error) sale
/// por el evento `voz` del módulo. Silenciar, reintentar y colgar llaman a las
/// mismas funciones que los botones de la web: nada se simula aquí.
@MainActor
final class VozNaru: NSObject, WKNavigationDelegate, WKUIDelegate {
    private(set) static var actual: VozNaru?

    let url: URL
    private let web: WKWebView
    private let enviar: ([String: Any]) -> Void
    private var colgada = false
    /// La página de la voz llegó a cargar (reintentar = volver a llamar, no recargar).
    private var cargada = false

    /// Empieza una llamada. Si ya había una, la cuelga antes: dos clientes a la vez se pisan.
    /// `url` es la web de la voz del ordenador emparejado (`Contrato.voz()`).
    static func empezar(url: URL, en ventana: UIWindow, enviar: @escaping ([String: Any]) -> Void) {
        actual?.colgar()
        let voz = VozNaru(url: url, enviar: enviar)
        actual = voz
        voz.montar(en: ventana)
        Task { await voz.arrancar() }
    }

    private init(url: URL, enviar: @escaping ([String: Any]) -> Void) {
        self.url = url
        self.enviar = enviar
        let config = WKWebViewConfiguration()
        config.allowsInlineMediaPlayback = true
        config.mediaTypesRequiringUserActionForPlayback = []
        config.userContentController.addUserScript(
            WKUserScript(source: Self.observador, injectionTime: .atDocumentEnd, forMainFrameOnly: true))
        web = WKWebView(frame: .zero, configuration: config)
        super.init()
        config.userContentController.add(Mensajero(self), name: "naru")
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = false
        web.isUserInteractionEnabled = false
        web.accessibilityElementsHidden = true
        web.isOpaque = false
        web.backgroundColor = .clear
        #if DEBUG
        web.isInspectable = true
        #endif
    }

    /// Detrás de todo, a tamaño de ventana: WebKit no duerme una vista que está en
    /// la ventana y no está oculta, aunque la tape la app.
    private func montar(en ventana: UIWindow) {
        web.frame = ventana.bounds
        web.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        ventana.insertSubview(web, at: 0)
        // Sin modo de audio en segundo plano, bloquear el iPhone corta la llamada: que no se bloquee solo.
        UIApplication.shared.isIdleTimerDisabled = true
    }

    private func arrancar() async {
        switch AVAudioApplication.shared.recordPermission {
        case .denied:
            return fallo("permiso", "La secre no puede usar el micrófono", nil)
        case .undetermined:
            guard await AVAudioApplication.requestRecordPermission() else {
                return fallo("permiso", "La secre no puede usar el micrófono", nil)
            }
        default:
            break
        }
        cargar()
    }

    private func cargar() {
        guard !colgada else { return }
        cargada = false
        // Sin Tailscale, la petición se queda colgada: mejor fallar pronto.
        web.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15))
    }

    // MARK: lo que pide la pantalla

    /// Pone el micro como se pide con el mismo `alternarMicro` del botón de la web.
    func silenciar(_ si: Bool) {
        ejecutar("""
        (() => {
          if (typeof silenciado === "undefined" || !window.secreVoz) return;
          if (silenciado !== \(si ? "true" : "false")) window.secreVoz.alternarMicro();
        })()
        """)
    }

    /// El toque que iOS pide a veces para dejar sonar la voz (el «Activar sonido» de la web).
    func activarSonido() {
        ejecutar("typeof reproducirVoz === 'function' && reproducirVoz()")
    }

    /// Volver a llamar: si la página no llegó a cargar, se recarga; si cargó, la
    /// acción de su caja de error (volver a llamar o reabrir los eventos).
    func reintentar() {
        guard !colgada else { return }
        guard cargada else {
            Task { await arrancar() }
            return
        }
        ejecutar("""
        (() => {
          const caja = document.getElementById("error");
          if (caja && !caja.hidden) return document.getElementById("error-accion").click();
          if (typeof colgar === "function" && typeof llamar === "function") colgar(true).then(llamar);
        })()
        """)
    }

    /// Cuelga como el botón de la web (`colgar()` de `voz/app/static/app.js`):
    /// cierra la conexión, para el micrófono y avisa a la caja con el `pc_id` de
    /// esta llamada (`POST api/colgar`, `keepalive` para que salga aunque la
    /// página se vaya). Luego vacía el WebView y lo quita de la ventana.
    /// Idempotente y sin bloquear: la pantalla se cierra en seguida.
    func colgar() {
        guard !colgada else { return }
        colgada = true
        if Self.actual === self {
            Self.actual = nil
            UIApplication.shared.isIdleTimerDisabled = false
        }
        web.evaluateJavaScript("""
        (() => {
          const llamada = typeof miLlamada !== "undefined" ? miLlamada : null;
          try { if (typeof colgar === "function") colgar(true); } catch (_) {}
          try { if (window.__pc) window.__pc.close(); } catch (_) {}
          if (llamada) {
            try {
              fetch("api/colgar", { method: "POST", keepalive: true,
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ llamada }) }).catch(() => {});
            } catch (_) {}
          }
          return !!llamada;
        })()
        """) { [self] _, _ in
            web.setMicrophoneCaptureState(.none)
            web.pauseAllMediaPlayback()
            // Un momento para que salga el aviso a la caja antes de vaciar la página.
            Task { @MainActor in
                try? await Task.sleep(for: .seconds(1))
                web.stopLoading()
                web.configuration.userContentController.removeScriptMessageHandler(forName: "naru")
                web.load(URLRequest(url: URL(string: "about:blank")!))
                web.removeFromSuperview()
            }
        }
    }

    private func ejecutar(_ js: String) {
        guard !colgada, cargada else { return }
        // evaluateJavaScript cuenta como gesto del usuario: el AudioContext y el play() de iOS arrancan.
        web.evaluateJavaScript(js, completionHandler: nil)
    }

    private func fallo(_ codigo: String, _ titulo: String, _ detalle: String?) {
        guard !colgada else { return }
        enviar(["tipo": "fallo", "codigo": codigo, "titulo": titulo, "detalle": detalle ?? ""])
    }

    fileprivate func recibir(_ cuerpo: Any) {
        guard !colgada, let d = cuerpo as? [String: Any], let tipo = d["tipo"] as? String else { return }
        switch tipo {
        case "estado", "nivel":
            enviar(d)
        case "lista":
            // La página es la de la voz y ya escucha: se llama como si se pulsara «Llamar».
            cargada = true
            web.evaluateJavaScript("llamar()", completionHandler: nil)
        case "ajena":
            fallo("pagina", "Esa no es la voz de la secre", "La dirección \(url.host() ?? "") responde con otra página.")
        default:
            break
        }
    }

    // MARK: WKUIDelegate

    /// El micrófono, solo para la web de la voz; la cámara (o lo que sea), nunca.
    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                 initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                 decisionHandler: @escaping @MainActor (WKPermissionDecision) -> Void) {
        let permitido = type == .microphone && !colgada
            && Contrato.permiteMicro(esquema: origin.protocol, host: origin.host,
                                     puerto: origin.port == 0 ? 443 : origin.port, voz: url)
        decisionHandler(permitido ? .grant : .deny)
    }

    // MARK: WKNavigationDelegate

    /// Dentro, solo la web de la voz; nada se abre fuera desde una vista que no se ve.
    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
        guard let destino = navigationAction.request.url else { return decisionHandler(.cancel) }
        let propia = destino.scheme == "about" || destino.host()?.lowercased() == url.host()?.lowercased()
        decisionHandler(propia ? .allow : .cancel)
    }

    /// Tailscale arriba pero la voz caída: el proxy responde 502 y eso no es la web.
    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse,
                 decisionHandler: @escaping @MainActor (WKNavigationResponsePolicy) -> Void) {
        if navigationResponse.isForMainFrame, let http = navigationResponse.response as? HTTPURLResponse,
           http.statusCode >= 400 {
            fallo("red", "La voz de la secre no contesta", "Responde \(http.statusCode): quizá está apagada en tu ordenador.")
            return decisionHandler(.cancel)
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        fallo(de: error)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        fallo(de: error)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        cargada = false
        fallo("red", "Se ha cortado la llamada", "La página de la voz se ha cerrado.")
    }

    private func fallo(de error: Error) {
        let e = error as NSError
        guard !(e.domain == NSURLErrorDomain && e.code == NSURLErrorCancelled) else { return }
        fallo("red", "No llego a la voz de la secre", "¿Está Tailscale encendido? \(e.localizedDescription)")
    }

    // MARK: la web, observada

    /// Se inyecta en la página de la voz. No toca su lógica: lee lo que ya pinta
    /// (`#app[data-estado]`, `#app[data-micro]`, `#mute`, `#activar-sonido`,
    /// `#error` y el atributo `nivel` del personaje) y lo manda a `naru`.
    private static let observador = """
    (() => {
      const naru = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.naru;
      if (!naru) return;
      const $ = (id) => document.getElementById(id);
      const app = $("app");
      if (!app || typeof llamar !== "function") { naru.postMessage({ tipo: "ajena" }); return; }
      const caja = $("error"), mute = $("mute"), sonido = $("activar-sonido"), personaje = $("personaje");
      let antes = "";
      const estado = () => {
        const d = {
          tipo: "estado",
          estado: typeof estadoActual === "string" ? estadoActual : (app.dataset.estado || "colgado"),
          silenciado: app.dataset.micro === "silenciado",
          micro: !!mute && !mute.disabled,
          sonido: !!sonido && !sonido.hidden,
          error: caja && !caja.hidden
            ? { titulo: ($("error-titulo") || {}).textContent || "", detalle: ($("error-detalle") || {}).textContent || "" }
            : null,
        };
        const s = JSON.stringify(d);
        if (s !== antes) { antes = s; naru.postMessage(d); }
      };
      new MutationObserver(estado).observe(document.body, {
        subtree: true, childList: true, characterData: true,
        attributes: true, attributeFilter: ["data-estado", "data-micro", "disabled", "hidden"],
      });
      let ultimo = 0, pendiente = 0;
      const nivel = () => {
        pendiente = 0; ultimo = Date.now();
        const v = personaje && personaje.getAttribute("nivel");
        naru.postMessage({ tipo: "nivel", nivel: v == null ? null : Number(v) });
      };
      if (personaje) new MutationObserver(() => {
        // ~15 veces por segundo como mucho: basta para las barras y no satura el puente.
        if (pendiente) return;
        pendiente = setTimeout(nivel, Math.max(0, 66 - (Date.now() - ultimo)));
      }).observe(personaje, { attributes: true, attributeFilter: ["nivel"] });
      estado();
      naru.postMessage({ tipo: "lista" });
    })();
    """
}

/// El controlador de contenido retiene a su manejador: así no retiene a `VozNaru`.
private final class Mensajero: NSObject, WKScriptMessageHandler {
    weak var voz: VozNaru?
    init(_ voz: VozNaru) { self.voz = voz }

    func userContentController(_ controller: WKUserContentController, didReceive mensaje: WKScriptMessage) {
        let cuerpo = mensaje.body
        MainActor.assumeIsolated { voz?.recibir(cuerpo) }
    }
}
