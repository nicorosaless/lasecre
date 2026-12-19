import ExpoModulesCore
import SwiftUI
import Speech
import UserNotifications

private let bundleNaru = "com.nicorosales.naru"

@MainActor
private enum Telefono {
    static var reconocimiento: SFSpeechRecognitionTask?

    /// El reconocedor en el idioma del iPhone (el primero de los preferidos); si iOS
    /// no lo tiene, el español, que es el idioma de la app.
    static func reconocedor() -> SFSpeechRecognizer? {
        Locale.preferredLanguages.first.flatMap { SFSpeechRecognizer(locale: Locale(identifier: $0)) }
            ?? SFSpeechRecognizer(locale: Locale(identifier: "es-ES"))
    }

    static func dictar(_ ruta: String) async -> String? {
        guard let url = URL(string: ruta), url.isFileURL, url.pathExtension == "m4a",
              url.resolvingSymlinksInPath().path.hasPrefix(NSHomeDirectory() + "/"),
              let voz = Telefono.reconocedor(),
              voz.supportsOnDeviceRecognition, reconocimiento == nil else { return nil }
        let permiso = await withCheckedContinuation { c in
            SFSpeechRecognizer.requestAuthorization { c.resume(returning: $0) }
        }
        guard permiso == .authorized else { return nil }
        let peticion = SFSpeechURLRecognitionRequest(url: url)
        peticion.requiresOnDeviceRecognition = true
        peticion.shouldReportPartialResults = false
        peticion.addsPunctuation = true
        defer { reconocimiento = nil }
        return await withCheckedContinuation { c in
            var hecho = false
            reconocimiento = voz.recognitionTask(with: peticion) { resultado, error in
                DispatchQueue.main.async {
                    guard !hecho, error != nil || resultado?.isFinal == true else { return }
                    hecho = true
                    c.resume(returning: resultado?.isFinal == true ? resultado?.bestTranscription.formattedString : nil)
                }
            }
        }
    }

    static var estado = "Sin activar"
    static var pendiente: String?
    static var alAbrir: ((String) -> Void)?
    static var tokenAPNs: String?
    static var solicitud: Task<Void, Never>?

    static func registrar() {
        guard let token = tokenAPNs, var sesion = Emparejamiento.leer() else { return }
        solicitud?.cancel()
        solicitud = Task {
            estado = "Activando…"
            let info = Bundle.main.infoDictionary ?? [:]
            #if DEBUG
            let entorno = "sandbox"
            #else
            let entorno = "produccion"
            #endif
            let datos = ["app": bundleNaru, "entorno": entorno, "nombre": UIDevice.current.name,
                         "apns": token, "version": info["CFBundleVersion"] as? String ?? ""]
            do {
                let r = try await enviar("api/dispositivo", datos, sesion)
                guard !Task.isCancelled, Emparejamiento.leer()?.token == sesion.token else { return }
                guard let clave = r["clave"] as? String, Data(base64URL: clave)?.count == 32 else {
                    estado = "Actualiza el servidor para activar los avisos"; return
                }
                sesion.clave = clave
                estado = sesion.guardar() ? "Activados en este iPhone" : "No se pudo guardar en el llavero"
            } catch {
                if !Task.isCancelled { estado = "No se pudo activar. Comprueba Tailscale y vuelve a intentarlo." }
            }
        }
    }

    static func enviar(_ ruta: String, _ datos: [String: String], _ sesion: Emparejamiento) async throws -> [String: Any] {
        guard let base = sesion.baseURL else { throw Contrato.Fallo.sinEmparejar }
        var p = URLRequest(url: base.appending(path: ruta), timeoutInterval: 12)
        p.httpMethod = "POST"
        p.setValue("Bearer " + sesion.token, forHTTPHeaderField: "Authorization")
        p.setValue("application/json", forHTTPHeaderField: "Content-Type")
        p.httpBody = try JSONSerialization.data(withJSONObject: datos)
        let (data, resp) = try await URLSession.shared.data(for: p)
        guard let http = resp as? HTTPURLResponse, (200...299).contains(http.statusCode),
              let obj = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw URLError(.badServerResponse)
        }
        return obj
    }

    static func abrir(_ id: String) {
        if let alAbrir { alAbrir(id) } else { pendiente = id }
    }
}

public final class NaruSubscriber: ExpoAppDelegateSubscriber, UNUserNotificationCenterDelegate {
    public func subscriberDidRegister() {
        let centro = UNUserNotificationCenter.current()
        centro.delegate = self
        let hecho = UNNotificationAction(identifier: "resuelto", title: "Resolver", options: [.authenticationRequired])
        let silencio = UNNotificationAction(identifier: "silenciar", title: "Silenciar", options: [.authenticationRequired])
        let respuesta = UNTextInputNotificationAction(identifier: "responder", title: "Responder", options: [.authenticationRequired],
                                                       textInputButtonTitle: "Enviar", textInputPlaceholder: "Para la secre")
        centro.setNotificationCategories([UNNotificationCategory(identifier: "aviso", actions: [respuesta, hecho, silencio],
                                                                  intentIdentifiers: [], options: [])])
    }

    public func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken token: Data) {
        Telefono.tokenAPNs = token.map { String(format: "%02x", $0) }.joined()
        Telefono.registrar()
    }

    public func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: Error) {
        Telefono.estado = "Apple no ha activado este iPhone. Vuelve a intentarlo."
    }

    public func application(_ application: UIApplication, didReceiveRemoteNotification info: [AnyHashable: Any],
                            fetchCompletionHandler hecho: @escaping (UIBackgroundFetchResult) -> Void) {
        guard let ids = info["borrar"] as? [String] else { hecho(.noData); return }
        let centro = UNUserNotificationCenter.current()
        centro.getDeliveredNotifications { avisos in
            let quitar = avisos.map(\.request).filter { ids.contains($0.content.userInfo["colapso"] as? String ?? $0.identifier) }
            centro.removeDeliveredNotifications(withIdentifiers: quitar.map(\.identifier))
            hecho(.newData)
        }
    }

    public func userNotificationCenter(_ center: UNUserNotificationCenter,
                                       willPresent notification: UNNotification) async -> UNNotificationPresentationOptions {
        // El servidor avisa incluso si una conexión suspendida parece viva.
        // Conserva las respuestas en el centro de notificaciones sin interrumpir el chat.
        let id = notification.request.content.userInfo["id"] as? String
        if id?.hasPrefix("chat:") == true { return [.list] }
        return [.banner, .list, .sound]
    }

    public func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive respuesta: UNNotificationResponse) async {
        let info = respuesta.notification.request.content.userInfo
        let id = info["id"] as? String ?? ""
        let accion = respuesta.actionIdentifier
        if accion == UNNotificationDefaultActionIdentifier {
            Telefono.abrir(id)
        } else if ["resuelto", "silenciar", "responder"].contains(accion),
                  let sesion = Emparejamiento.leer(), id.range(of: "^(ev_)?[a-z0-9]{8}$", options: .regularExpression) != nil {
            var datos = ["accion": accion, "origen": "notificacion", "uid": UUID().uuidString]
            if let texto = (respuesta as? UNTextInputNotificationResponse)?.userText { datos["texto"] = texto }
            guard let cuerpo = try? JSONSerialization.data(withJSONObject: datos), let uid = datos["uid"] else { return }
            let envio = PendientesNaru.Envio(ruta: "api/avisos/\(id)/respuesta", cuerpo: cuerpo)
            let guardado = (try? PendientesNaru.guardar(envio, uid: uid, sesion: sesion)) != nil
            let resultado = await PendientesNaru.enviar(envio, sesion)
            if resultado != .pendiente { PendientesNaru.quitar(uid) }
            if resultado != .enviado {
                let aviso = UNMutableNotificationContent()
                let pendiente = guardado && resultado == .pendiente
                aviso.title = pendiente ? "Acción pendiente" : "Acción no enviada"
                aviso.body = pendiente ? "Abre la secre con conexión para reintentar durante las próximas 24 horas." : "Revisa el aviso en la secre."
                aviso.userInfo = ["id": id]
                try? await center.add(UNNotificationRequest(identifier: UUID().uuidString, content: aviso, trigger: nil))
            }
        }
    }
}

public final class NaruModule: Module {
    public func definition() -> ModuleDefinition {
        Name("NaruNativo")
        Events("abrir", "voz")
        OnStartObserving {
            Task { @MainActor in
                Telefono.alAbrir = { [weak self] id in self?.sendEvent("abrir", ["id": id]) }
                if let id = Telefono.pendiente { Telefono.pendiente = nil; Telefono.abrir(id) }
            }
        }
        OnStopObserving { Task { @MainActor in Telefono.alAbrir = nil } }
        AsyncFunction("sesion") { (base: String, token: String) async in
            await MainActor.run {
                guard URL(string: base)?.scheme == "https", !token.isEmpty else { return }
                if Emparejamiento.leer()?.token != token {
                    Telefono.solicitud?.cancel()
                    PendientesNaru.borrarTodo()
                    _ = Emparejamiento(clave: "", token: token, base: base).guardar()
                }
            }
        }
        AsyncFunction("olvidar") { () async in
            await MainActor.run {
                Telefono.solicitud?.cancel()
                Telefono.pendiente = nil
                Telefono.estado = "Sin activar"
                PendientesNaru.borrarTodo()
                Emparejamiento.borrar()
                UNUserNotificationCenter.current().removeAllDeliveredNotifications()
            }
        }
        AsyncFunction("reintentar") { () async -> Int in await PendientesNaru.vaciar() }
        AsyncFunction("leerBandeja") { (base: String, token: String) -> String? in
            let s = Emparejamiento(clave: "", token: token, base: base)
            guard let datos = try? Data(contentsOf: PendientesNaru.bandeja),
                  let claro = try? PendientesNaru.abrir(datos, s) else { return nil }
            return String(data: claro, encoding: .utf8)
        }
        AsyncFunction("guardarBandeja") { (base: String, token: String, texto: String) throws in
            let s = Emparejamiento(clave: "", token: token, base: base)
            try PendientesNaru.escribir(PendientesNaru.cifrar(Data(texto.utf8), s), en: PendientesNaru.bandeja)
        }
        AsyncFunction("activar") { (pedir: Bool) async throws -> String in
            let centro = UNUserNotificationCenter.current()
            let primera = await centro.notificationSettings().authorizationStatus == .notDetermined
            if pedir || primera { _ = try await centro.requestAuthorization(options: [.alert, .sound, .badge]) }
            let permiso = await centro.notificationSettings().authorizationStatus
            return await MainActor.run {
                guard permiso == .authorized || permiso == .provisional else {
                    Telefono.estado = permiso == .denied ? "Permite los avisos en Ajustes de iOS" : "Sin activar"
                    return Telefono.estado
                }
                Telefono.estado = "Activando…"
                UIApplication.shared.registerForRemoteNotifications()
                return "Activando…"
            }
        }
        AsyncFunction("dictar") { (ruta: String) async -> String? in await Telefono.dictar(ruta) }
        AsyncFunction("estado") { () async -> String in await MainActor.run { Telefono.estado } }
        // La llamada (`VozNaru`): el audio lo lleva la web de la voz sin su interfaz y la
        // pantalla la pinta React Native con lo que llega por el evento `voz`.
        AsyncFunction("vozEmpezar") {
            // En plena transición del modal la vista aún puede no tener ventana: entonces, la de la escena.
            let ventana = self.appContext?.utilities?.currentViewController()?.view.window
                ?? UIApplication.shared.connectedScenes.compactMap { ($0 as? UIWindowScene)?.keyWindow }.first
            guard let ventana else { throw NSError(domain: "Naru", code: 1) }
            // Sin emparejar (o sin base https) no hay a quién llamar: falla aquí, nunca otro ordenador.
            guard let voz = try? Contrato.voz() else {
                throw NSError(domain: "Naru", code: 2, userInfo: [NSLocalizedDescriptionKey: "Sin ordenador emparejado"])
            }
            MainActor.assumeIsolated {
                VozNaru.empezar(url: voz, en: ventana) { [weak self] d in self?.sendEvent("voz", d) }
            }
        }.runOnQueue(.main)
        AsyncFunction("vozSilenciar") { (si: Bool) in
            MainActor.assumeIsolated { VozNaru.actual?.silenciar(si) }
        }.runOnQueue(.main)
        AsyncFunction("vozSonido") {
            MainActor.assumeIsolated { VozNaru.actual?.activarSonido() }
        }.runOnQueue(.main)
        AsyncFunction("vozReintentar") {
            MainActor.assumeIsolated { VozNaru.actual?.reintentar() }
        }.runOnQueue(.main)
        AsyncFunction("vozColgar") {
            MainActor.assumeIsolated { VozNaru.actual?.colgar() }
        }.runOnQueue(.main)
    }
}
