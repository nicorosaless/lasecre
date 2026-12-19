import { useIsFocused } from "@react-navigation/native";
import * as DocumentPicker from "expo-document-picker";
import { Image } from "expo-image";
import * as LocalAuthentication from "expo-local-authentication";
import * as WebBrowser from "expo-web-browser";
import { useEffect, useRef, useState } from "react";
import { Alert, AppState, Pressable, ScrollView, Text, TextInput, useWindowDimensions, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { confirmarAccion } from "../estado/proteccion";
import { CampoWeb } from "./CampoWeb";
import type { EdicionWeb, GestoWeb, ImagenControl } from "../api/cliente";
import type { Tarea } from "../datos/navegador";
import { useClienteReal } from "../estado/real";
import { useTema } from "../tema/apariencia";
import { CuentaWeb } from "./CuentaWeb";
import { Icono } from "../ui/Icono";
import { Boton, F } from "../ui/base";

/** La imagen y el permiso pertenecen a esta pantalla, nunca al hilo. */
export function ControlWeb({ tarea, disponible, conectado }: { tarea: Tarea; disponible: boolean; conectado: boolean }) {
  const cliente = useClienteReal();
  const t = useTema();
  const { width } = useWindowDimensions();
  const ins = useSafeAreaInsets();
  const enfocada = useIsFocused();
  const permiso = useRef("");
  const seq = useRef(0);
  const generacion = useRef(0);
  const bloqueo = useRef(false);
  const [espacio, medir] = useState(0);
  const [ocupado, setOcupado] = useState("");
  const [error, setError] = useState("");
  const [foto, setFoto] = useState<ImagenControl | null>(null);
  const [campo, setCampo] = useState<EdicionWeb | null>(null);
  const [pausa, setPausa] = useState(false);
  const tu = disponible && tarea.control === "tu";

  const direccion = useRef<React.ComponentRef<typeof TextInput>>(null);
  const editando = useRef(false);
  const zoom = useRef(1);
  const inicio = useRef<number | null>(null);
  const desplazado = useRef(false);
  const refrescando = useRef(false);

  function limpiar() {
    generacion.current++;
    permiso.current = "";
    setFoto(null);
    setCampo(null);
    direccion.current?.clear();
    editando.current = false;
  }
  useEffect(() => {
    if (!tu || !enfocada || !conectado) limpiar();
  }, [tu, enfocada, conectado]);
  useEffect(() => {
    const sub = AppState.addEventListener("change", estado => {
      // El selector de Contraseñas y Face ID pasan por inactive.
      if (estado === "background") limpiar();
    });
    return () => { sub.remove(); generacion.current++; permiso.current = ""; };
  }, []);
  useEffect(() => {
    if (!pausa) return;
    const fin = setTimeout(() => setPausa(false), 2000);
    return () => clearTimeout(fin);
  }, [pausa]);

  // Un único fotograma en vuelo. Las lecturas no prorrogan la sesión ni
  // sustituyen una respuesta posterior a un gesto.
  useEffect(() => {
    if (!tu || !cliente || !enfocada || !conectado || campo || !foto || (foto.privada && !foto.emergente)) return;
    const g = generacion.current;
    const timer = setInterval(async () => {
      if (!permiso.current || bloqueo.current || refrescando.current || editando.current || inicio.current !== null ||
          AppState.currentState !== "active") return;
      refrescando.current = true;
      const n = ++seq.current;
      try {
        const f = await cliente.gestoWeb(tarea.id, permiso.current, n, { tipo: "ver" });
        if (generacion.current === g && n === seq.current && "jpeg" in f) {
          setFoto({ ...f, sitio: f.sitio || tarea.sitio });
          setError(anterior => anterior.startsWith("Vista pausada") ? "" : anterior);
        }
      } catch {
        if (generacion.current === g && n === seq.current) setError("Vista pausada. Pulsa Actualizar para comprobar la conexión.");
      } finally { refrescando.current = false; }
    }, 1500);
    return () => clearInterval(timer);
  }, [tu, cliente, enfocada, conectado, !!foto, foto?.privada, foto?.emergente, campo, tarea.id]);

  async function hacer(accion: "tomar" | "devolver" | "seguir_tu" | GestoWeb) {
    if (!cliente || bloqueo.current || !enfocada || !conectado) return;
    bloqueo.current = true;
    const g = generacion.current;
    setError("");
    setOcupado(accion === "tomar" ? "Tomando el control…" : accion === "devolver" ? "Devolviendo…" : "Actualizando…");
    try {
      if (accion === "tomar") {
        const r = await LocalAuthentication.authenticateAsync({ promptMessage: "Tomar el control del navegador", cancelLabel: "Cancelar" });
        if (!r.success || g !== generacion.current) return;
        const f = await cliente.tomarControl(tarea.id);
        if (g !== generacion.current) return;
        permiso.current = f.permiso;
        zoom.current = 1;
        seq.current = 0;
        const { permiso: _permiso, ...imagen } = f;
        setFoto({ ...imagen, sitio: imagen.sitio || tarea.sitio });
      } else if (accion === "devolver" || accion === "seguir_tu") {
        if (accion === "seguir_tu") await cliente.seguirTu(tarea.id);
        else await cliente.devolverControl(tarea.id, permiso.current);
        limpiar();
        setPausa(true);
      } else {
        if (accion.tipo === "acceder") {
          setOcupado("Comprobando acceso…");
          if (!await confirmarAccion("Usar la cuenta guardada y su segundo factor en " + accion.sitio + ".", "Iniciar sesión") ||
              g !== generacion.current) return;
        }
        if (accion.tipo === "archivo") setOcupado("Adjuntando archivo…");
        const f = await cliente.gestoWeb(tarea.id, permiso.current, ++seq.current, accion);
        if (g !== generacion.current) return;
        if ("edicion" in f) {
          if (f.campo.tipo === "file") {
            setOcupado("Elige un archivo…");
            const r = await DocumentPicker.getDocumentAsync({ type: "*/*", multiple: false, copyToCacheDirectory: false });
            if (r.canceled || g !== generacion.current) return;
            const archivo = r.assets[0];
            const limite = 25 * 1024 * 1024;
            if (!archivo || (archivo.size ?? 0) > limite) throw new Error("Elige un archivo de hasta 25 MB.");
            const nombre = archivo.name.replace(/[\u0000-\u001f\u202a-\u202e\u2066-\u2069]/g, "_");
            if (!await confirmarAccion(f.sitio + " podrá leer «" + nombre + "» al adjuntarlo, incluso antes de enviar el formulario." +
                (f.campo.acepta ? "\nFormatos admitidos: " + f.campo.acepta : ""), "Compartir archivo") || g !== generacion.current) return;
            const datos = await (await fetch(archivo.uri)).blob();
            if (!datos.size || datos.size > limite) throw new Error("Elige un archivo de entre 1 byte y 25 MB.");
            if (g !== generacion.current) return;
            bloqueo.current = false;
            return await hacer({ tipo: "archivo", edicion: f.edicion, nombre, datos, confirmado: true });
          } else if (f.campo.tipo === "submit" || f.campo.tipo === "button") {
            const enviar = f.campo.tipo === "submit";
            const texto = f.sitio + "\n\n«" + f.campo.etiqueta + "»\n\n" +
              (enviar ? "Se enviará el formulario con sus valores actuales." : "El sitio ejecutará esta acción una vez.");
            if (await confirmarAccion(texto, enviar ? "Enviar formulario" : "Pulsar botón") && g === generacion.current) {
              bloqueo.current = false;
              return await hacer({ tipo: "aplicar", edicion: f.edicion, valor: "", confirmado: true });
            }
          } else setCampo(f);
        } else if ("consulta" in f) {
          Alert.prompt("Buscar en " + f.sitio, "Solo texto de búsqueda. No escribas claves ni códigos.", [
            { text: "Cancelar", style: "cancel" },
            { text: "Buscar", onPress: texto => {
              if (texto?.trim() && g === generacion.current) void hacer({ tipo: "buscar", consulta: f.consulta, texto });
            } },
          ]);
        } else if ("destino" in f) {
          Alert.alert("¿Abrir otro sitio?", "Pasarás a " + f.destino + " en la misma pestaña.", [
            { text: "Cancelar", style: "cancel" },
            { text: "Abrir", onPress: () => {
              if (g === generacion.current) void hacer({ tipo: "continuar", confirmacion: f.confirmacion });
            } },
          ]);
        } else setFoto({ ...f, sitio: f.sitio || tarea.sitio });
      }
    } catch (e) {
      if (g === generacion.current) {
        if (accion === "devolver") limpiar();
        setError(e instanceof Error ? e.message : "No se pudo completar el gesto.");
      }
    } finally {
      bloqueo.current = false;
      setOcupado("");
    }
  }

  if (!disponible) return null;
  const off = !!ocupado || !conectado;
  const controlando = tu && !!foto && !!permiso.current;
  const ancho = foto && espacio && foto.alto ? Math.min(width, espacio * foto.ancho / foto.alto) : width;
  const alto = foto?.ancho ? ancho * foto.alto / foto.ancho : 0;
  const control = (tipo: "atras" | "adelante" | "recargar", label: string, activo: boolean) =>
    <Pressable accessibilityRole="button" accessibilityLabel={label} disabled={!activo || off}
      onPress={() => void hacer({ tipo })} style={{ width: 42, height: 44, alignItems: "center", justifyContent: "center", opacity: activo ? 1 : 0.3 }}>
      <Icono n={tipo === "atras" ? "back" : tipo === "adelante" ? "chev" : "retry"} size={22} color={t.t1} />
    </Pressable>;
  return <View style={{ flex: tarea.control === "naru" ? 0 : 1, backgroundColor: t.card, paddingBottom: tarea.control === "naru" ? 0 : ins.bottom }}>
    <View style={{ flexDirection: "row", alignItems: "center", gap: 12, padding: 14 }}>
      <Text style={[F.nota, { color: t.t2, flex: 1 }]} accessibilityLiveRegion="polite">
        {ocupado || (!conectado ? "Sin conexión" : controlando ? foto?.emergente ? "Ventana emergente" : "Devolver no aprueba nada." : tarea.control === "naru" ? "Vista previa de escritorio" : "La secre está en pausa")}
      </Text>
      <View style={{ flexDirection: "row", maxWidth: "60%" }}>
        {controlando && foto?.emergente ? <Boton compacto disabled={off} onPress={() => void hacer({ tipo: "cerrar_ventana" })}>Cerrar ventana</Boton>
          : controlando ? <Boton compacto tipo="pri" disabled={off} onPress={() => void hacer("devolver")}>Devolver</Boton>
          : <Boton compacto tipo="pri" disabled={off || pausa} onPress={() => void hacer("tomar")}>{tarea.control === "naru" ? "Tomar el control" : "Recuperar control"}</Boton>}
      </View>
    </View>
    {tarea.control === "nadie" && !controlando && !pausa && <View style={{ paddingHorizontal: 14, paddingBottom: 12 }}>
      <Text style={[F.nota, { color: t.t2, marginBottom: 8 }]}>¿Sigo yo? Retomar la tarea no aprueba ninguna acción.</Text>
      <Boton disabled={off} onPress={() => void hacer("seguir_tu")}>Sigue tú</Boton>
    </View>}
    {error ? <Text accessibilityRole="alert" style={[F.apoyo, { marginHorizontal: 16, marginBottom: 8, color: t.hot }]}>{error}</Text> : null}
    {controlando && foto ? <>
      {campo && <CampoWeb edicion={campo} cancelar={() => setCampo(null)} aplicar={valor => {
        setCampo(null);
        void hacer({ tipo: "aplicar", edicion: campo.edicion, valor, confirmado: true });
      }} />}
      {foto.ventana && <Pressable accessibilityRole="button" disabled={off}
        onPress={() => void hacer({ tipo: "abrir_ventana", ventana: foto.ventana! })} style={{ backgroundColor: t.quote, padding: 14 }}>
        <Text style={[F.apoyoM, { color: t.t1 }]}>Abrir ventana de {foto.ventana} ↗</Text>
      </Pressable>}
      <View style={{ flexDirection: "row", alignItems: "center", paddingHorizontal: 6, paddingBottom: 8 }}>
        {control("atras", "Atrás", foto.atras)}
        {control("adelante", "Adelante", foto.adelante)}
        <TextInput ref={direccion} key={foto.sitio} defaultValue={foto.sitio} accessibilityLabel="Dirección web"
          keyboardType="url" returnKeyType="go" autoCapitalize="none" autoCorrect={false} selectTextOnFocus
          onFocus={() => { editando.current = true; }}
          onBlur={() => { editando.current = false; direccion.current?.setNativeProps({ text: foto.sitio }); }}
          onSubmitEditing={({ nativeEvent }) => {
            const url = nativeEvent.text.trim();
            if (url) void hacer({ tipo: "direccion", url: url.includes("://") ? url : "https://" + url });
          }}
          style={{ flex: 1, height: 42, backgroundColor: t.quote, borderRadius: 21, paddingHorizontal: 14, color: t.t1 }} />
        {control("recargar", "Recargar", !foto.privada)}
      </View>
      <View style={{ flexDirection: "row", alignItems: "center", paddingHorizontal: 10, gap: 6 }}>
        {(["movil", "escritorio"] as const).map(modo => {
          const activo = (foto.modo ?? "escritorio") === modo;
          return <Pressable key={modo} accessibilityRole="button" accessibilityState={{ selected: activo }}
            disabled={off || activo} onPress={() => void hacer({ tipo: "modo", modo })}
            style={{ flex: 1, alignItems: "center", justifyContent: "center", minHeight: 44, borderRadius: 16, backgroundColor: activo ? t.quote : t.card }}>
            <Text style={[activo ? F.apoyoM : F.apoyo, { color: activo ? t.t1 : t.t2 }]}>{modo === "movil" ? "Móvil" : "Escritorio"}</Text>
          </Pressable>;
        })}
        {/^(?:[a-z0-9-]+[.])+[a-z][a-z0-9-]*$/i.test(foto.sitio) &&
          <Pressable accessibilityRole="button" disabled={off} style={{ minHeight: 44, justifyContent: "center", paddingHorizontal: 8 }}
            onPress={() => Alert.alert("Abrir en el iPhone", "Se abrirá la portada de " + foto.sitio + " en Safari. Tu sesión del iPhone y la de la secre son independientes.", [
              { text: "Cancelar", style: "cancel" },
              { text: "Abrir", onPress: () => void WebBrowser.openBrowserAsync("https://" + foto.sitio + "/").catch(() => setError("Safari no pudo abrir el sitio.")) },
            ])}>
            <Text style={[F.apoyoM, { color: t.t1 }]}>Safari ↗</Text>
          </Pressable>}
      </View>
      {foto.privada ? <ScrollView contentContainerStyle={{ flexGrow: 1, padding: 22, justifyContent: "center", gap: 12 }}>
        <Icono n="lock" size={32} color={t.t1} />
        <Text style={[F.cuerpoM, { color: t.t1 }]}>Página privada en {foto.sitio}</Text>
        <Text style={[F.apoyo, { color: t.t2 }]}>
          {foto.cuenta === "guardada" ? "Hay una cuenta en pw. " : "La imagen está oculta. "}
          {foto.acceso ? "Puedes iniciar sesión aquí con el segundo factor guardado." : foto.ventana ? "Abre el acceso en una ventana separada para comprobar el dominio." : foto.emergente ? "Cierra la ventana para volver a la página original." : "Devuelve el control para que la secre continúe."}
        </Text>
        {foto.acceso && <Boton tipo="pri" disabled={off} onPress={() => void hacer({ tipo: "acceder", sitio: foto.sitio, acceso: foto.acceso!, confirmado: true })}>Iniciar sesión con pw</Boton>}
        <Boton compacto disabled={off} onPress={() => void hacer({ tipo: "ver" })}>Comprobar acceso</Boton>
        {foto.cuenta === "nueva" && <CuentaWeb key={foto.sitio} sitio={foto.sitio} guardar={async (usuario, clave) => {
          if (!cliente || !permiso.current || bloqueo.current) throw new Error("Recupera el control para continuar.");
          const g = generacion.current;
          const r = await cliente.guardarCuentaWeb(tarea.id, permiso.current, foto.sitio, usuario, clave);
          if (!r.ok) throw new Error("No se pudo guardar la cuenta.");
          if (generacion.current === g) await hacer({ tipo: "ver" });
        }} />}
      </ScrollView> : <ScrollView key={foto.modo} onLayout={e => medir(e.nativeEvent.layout.height)} onScroll={e => { zoom.current = e.nativeEvent.zoomScale || 1; }} scrollEventThrottle={32}
        contentContainerStyle={{ flexGrow: 1, alignItems: "center", justifyContent: "center" }} minimumZoomScale={1} maximumZoomScale={4} centerContent>
        <Pressable disabled={off}
          onTouchStart={e => {
            desplazado.current = e.nativeEvent.touches.length !== 1;
            inicio.current = desplazado.current ? null : e.nativeEvent.pageY;
          }}
          onTouchMove={e => {
            if (e.nativeEvent.touches.length !== 1) { inicio.current = null; desplazado.current = true; }
            else if (inicio.current !== null && Math.abs(e.nativeEvent.pageY - inicio.current) > 12) desplazado.current = true;
          }}
          onTouchCancel={() => { inicio.current = null; desplazado.current = true; }}
          onTouchEnd={e => {
            const y = inicio.current;
            inicio.current = null;
            if (y === null || zoom.current > 1.01 || e.nativeEvent.touches.length) return;
            const dy = y - e.nativeEvent.pageY;
            if (Math.abs(dy) > 24) {
              desplazado.current = true;
              void hacer({ tipo: "desplazar", x: 0.5, y: Math.min(1, Math.max(0, .5 + dy / (2 * alto))) });
            }
          }} accessibilityLabel="Página web. Toca un campo para editarlo o un botón para revisarlo" onPress={({ nativeEvent: e }) => {
          if (desplazado.current) return;
          void hacer({ tipo: "toque", x: e.locationX / ancho, y: e.locationY / alto });
        }} style={{ width: ancho, height: alto }}>
          <Image pointerEvents="none" source={{ uri: "data:image/jpeg;base64," + foto.jpeg }} cachePolicy="none" style={{ width: ancho, height: alto }} />
        </Pressable>
      </ScrollView>}

      {!foto.privada && <View style={{ flexDirection: "row", padding: 12, gap: 6 }}>
        <Boton compacto disabled={off} onPress={() => void hacer({ tipo: "desplazar", x: 0.5, y: 0.1 })}>Subir</Boton>
        <Boton compacto disabled={off} onPress={() => void hacer({ tipo: "ver" })}>Actualizar</Boton>
        <Boton compacto disabled={off} onPress={() => void hacer({ tipo: "desplazar", x: 0.5, y: 0.9 })}>Bajar</Boton>
      </View>}
    </> : null}
  </View>;
}
