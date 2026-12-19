import { Image } from "expo-image";
import * as Haptics from "expo-haptics";
import * as LocalAuthentication from "expo-local-authentication";
import { StatusBar } from "expo-status-bar";
import { useEffect, useRef, useState } from "react";
import { Alert, Modal, KeyboardAvoidingView, ScrollView, Keyboard, Pressable, Text, TextInput, useWindowDimensions, View } from "react-native";
import Animated, { useAnimatedStyle, useReducedMotion, useSharedValue, withTiming } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { fuenteFotograma, tareaViva, type Fotograma, type Objetivo, type Tarea } from "../datos/navegador";
import { idAprobacion, useChat } from "../estado/chat";
import { useAccionesNavegador, useAhora, useEstadoNavegador, useFotograma, useTarea } from "../estado/navegador";
import { useNav } from "../navegacion";
import { useTema } from "../tema/apariencia";
import { BARRA_OSCURA, R, SOMBRA } from "../tema/tokens";
import { Baldosa, Boton, Enlace, F, Ilus, Tarjeta } from "../ui/base";
import { Icono, type NombreIcono } from "../ui/Icono";
import { SecreAnimada } from "../ui/Secre";
import { useMenu, type VistaRef } from "../ui/menu";
import { ControlWeb } from "./ControlWeb";
import { TarjetaSecreto } from "./chat/piezas";
import { useChatReal, useNavegadorReal } from "../estado/real";
import { estadoWeb, frescuraReal } from "../estado/navegadorReal";
import { estadoTarjeta } from "./chat/TarjetaNavegador";

/** Host de lo que escribes en la barra, con una regex estricta: nada de `evil.com?x=.upc.edu`. */
export function hostDe(dir: string): string | null {
  const m = /^(?:https?:\/\/)?([a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+)(?::\d+)?(?:[/?#]|$)/i.exec(dir.trim());
  return m?.[1]?.toLowerCase() ?? null;
}

/** El dominio de la tarea y su inicio de sesión: fuera de aquí, navegar pide confirmación. */
function dentroDelDominio(dir: string, sitio: string): boolean {
  const h = hostDe(dir);
  if (!h) return false;
  const base = sitio.split(".").slice(-2).join(".");
  return h === sitio || h === base || h.endsWith(`.${base}`);
}

/**
 * Pantalla Navegador (§4.5). Modo «Naru conduce» y modo «tú conduces», con el traspaso entre los
 * dos (Face ID si la tarea es en Helium), «nadie al mando» y, sin `navegador_en_vivo`, una vista
 * previa de solo lectura con el aviso «Pronto».
 */
export function NavegadorPantalla({ params }: { params: { tarea: string } }) {
  const tarea = useTarea(params.tarea);
  if (!tarea) return <SinTarea />;
  return <PantallaTarea tarea={tarea} />;
}

/** La tarea ya no está (p. ej., tras reiniciar la demo): solo cerrar. */
function SinTarea() {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const nav = useNav();
  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <StatusBar style="light" />
      <View style={{ backgroundColor: BARRA_OSCURA.bg, paddingTop: ins.top }}>
        <View style={{ height: 56, flexDirection: "row", alignItems: "center", paddingHorizontal: 12 }}>
          <BotonBarra n="close" label="Volver al chat" onPress={() => nav.goBack()} />
        </View>
      </View>
      <Centro ilus="portatil" titulo="Esta tarea ya no está" texto="Vuelve al chat para ver cómo va." />
    </View>
  );
}

function SesionWeb({ tarea, foto }: { tarea: Tarea; foto: Fotograma | null }) {
  const t = useTema();
  const { width } = useWindowDimensions();
  const { conectado, items, enviarSecreto, cancelarSecreto } = useChatReal();
  const { pasos } = useEstadoNavegador();
  const viva = tareaViva(tarea);
  const [cerrada, setCerrada] = useState("");
  const dato = items.find(i => i.clase === "secreto" && i.id === tarea.cajitaId);
  const hora = (ms: number) => new Date(ms).toLocaleTimeString("es-ES", {hour: "2-digit", minute: "2-digit"});
  const lista = pasos[tarea.id] ?? (tarea.paso_actual ? [tarea.paso_actual] : []);
  const disponible = tarea.estado === "trabajando" && tarea.capacidades.tomar_control;
  return <>
    <ControlWeb tarea={tarea} disponible={disponible} conectado={conectado} />
    {(!disponible || tarea.control === "naru") && <ScrollView automaticallyAdjustKeyboardInsets keyboardShouldPersistTaps="handled" contentContainerStyle={{ paddingBottom: 60 }}>
    <View style={{ padding: 18, gap: 6 }}>
      <Text accessibilityLiveRegion="polite" style={[F.cuerpoM, { color: t.t1 }]}>{estadoWeb(tarea)}</Text>
      <Text style={[F.apoyo, { color: t.t2 }]}>{tarea.titulo}</Text>
      <Text style={[F.nota, { color: t.t2 }]}>Inicio {hora(tarea.iniciada)} · {viva ? "Último cambio" : "Fin"} {hora(tarea.actualizada)}</Text>
      {viva && <Text style={[F.nota, { color: t.t2 }]}>{conectado ? "Cerrar esta vista deja la tarea en marcha. Para detenerla, usa el menú superior." : "Sin conexión. La tarea puede seguir en tu ordenador."}</Text>}
    </View>
    {viva && conectado && dato?.clase === "secreto" && dato.token && dato.st === "pide" ?
      <View style={{ paddingHorizontal: 16 }}>
        <Boton compacto onPress={() => setCerrada("")}>Verificar acceso</Boton>
        <Modal transparent animationType="fade" visible={cerrada !== dato.id} onRequestClose={() => setCerrada(dato.id)}>
          <KeyboardAvoidingView behavior="padding" style={{ flex: 1, backgroundColor: "#0008", justifyContent: "center" }}>
            <Pressable accessibilityLabel="Volver a la tarea" onPress={() => setCerrada(dato.id)} style={{ position: "absolute", inset: 0 }} />
            <View style={{ alignSelf: "center", width: "100%", maxWidth: 480 }}>
              <View style={{ paddingHorizontal: 16 }}>
                <TarjetaSecreto key={dato.id} real={{
                  codigo: dato.codigo, caduca: dato.caduca, host: dato.host,
                  titulo: dato.etiqueta || "Verifica tu acceso", sub: dato.texto, error: dato.error,
                  enviar: valor => enviarSecreto(dato.token!, { [dato.campo]: valor }),
                  cancelar: () => void cancelarSecreto(dato.token!),
                }} />
              </View>
            </View>
          </KeyboardAvoidingView>
        </Modal>
      </View>
      : viva && (tarea.faseWeb === "acceso" || tarea.cajitaId) ?
        <Text style={[F.apoyo, { color: t.t2, marginHorizontal: 18 }]}>La página de acceso está oculta. Si hace falta un código, podrás introducirlo aquí sin enviarlo al chat.</Text>
      : viva && conectado && foto ?
        <ScrollView key={foto.id} maximumZoomScale={4} minimumZoomScale={1} centerContent style={{ height: Math.min(width * 1.3, width * foto.alto / foto.ancho) }}>
          <ImagenFotograma f={foto} ancho={width} alto={width * foto.alto / foto.ancho} conduce={false} enVivo={false} />
        </ScrollView> : null}
    <View style={{ padding: 18, gap: 12 }}>
      {lista.map(p => <View key={p.n} style={{ flexDirection: "row", alignItems: "center", gap: 10 }}>
        <Icono n={p.resultado === "ok" ? "ok" : p.resultado === "error" ? "alert" : "clock"} size={18} color={p.resultado === "error" ? t.hot : t.t2} />
        <Text style={[F.apoyo, { color: t.t1, flex: 1 }]}>{p.frase}</Text>
        <Text style={[F.nota, { color: t.t2 }]}>{hora(p.empezado)}</Text>
      </View>)}
    </View>
  </ScrollView>}
  </>;
}

function PantallaTarea({ tarea }: { tarea: Tarea }) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const { width: W } = useWindowDimensions();
  const s = useEstadoNavegador();
  const n = useAccionesNavegador();
  const nav = useNav();
  const menu = useMenu();
  const masRef = useRef<VistaRef>(null);
  const fotograma = useFotograma(tarea.id);
  const viva = tareaViva(tarea);
  const real = useNavegadorReal();
  const enVivo = s.capacidades.navegador_en_vivo;
  const sinConexion = s.conexion.estado === "sin_conexion" && viva;
  const tu = viva && tarea.control === "tu" && enVivo;
  const nadie = viva && tarea.control === "nadie" && enVivo;
  const conduce = viva && tarea.control === "naru";

  /* traspaso: Face ID (solo Helium) → «Tomando el control…» → modo tú */
  const [tomando, setTomando] = useState<"no" | "faceid" | "confirmando">("no");
  /* B1: la acción va en una ref y el efecto solo depende de `tomando`; al vencer se vuelve a mirar si se puede */
  const alConfirmar = useRef(() => {});
  alConfirmar.current = () => {
    setTomando("no");
    if (tareaViva(tarea) && tarea.capacidades.tomar_control) n.tomarControl(tarea.id);
  };
  useEffect(() => {
    if (tomando !== "confirmando") return;
    const tm = setTimeout(() => alConfirmar.current(), 1200);
    return () => clearTimeout(tm);
  }, [tomando]);
  const tomar = async () => {
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => {});
    if (tarea.navegador !== "helium") return setTomando("confirmando");
    try {
      const bio = (await LocalAuthentication.hasHardwareAsync()) && (await LocalAuthentication.isEnrolledAsync());
      // Sin Face ID configurado: la hoja simulada solo en desarrollo (simulador); en una build, el código del iPhone (I10).
      if (!bio && __DEV__) return setTomando("faceid");
      const r = await LocalAuthentication.authenticateAsync({
        promptMessage: "Tomar el control de tus cuentas",
        cancelLabel: "Cancelar",
        disableDeviceFallback: false,
      });
      setTomando(r.success ? "confirmando" : "no");
    } catch {
      setTomando(__DEV__ ? "faceid" : "no");
    }
  };

  /* devolver: «Tomar el control» deshabilitado 2 s; la primera vez, «Devolver no aprueba nada» */
  const [bloqueoHasta, setBloqueoHasta] = useState(0);
  const [primeraDevolucion, setPrimeraDevolucion] = useState(false);
  useEffect(() => {
    if (!bloqueoHasta) return;
    const tm = setTimeout(() => setBloqueoHasta(0), Math.max(0, bloqueoHasta - Date.now()));
    return () => clearTimeout(tm);
  }, [bloqueoHasta]);
  const devolver = () => {
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => {});
    setPrimeraDevolucion(s.devoluciones === 0);
    setBloqueoHasta(Date.now() + 2000);
    n.devolverControl(tarea.id);
  };

  /* pista «Toma el control para usarla» al tocar la imagen mientras conduce Naru */
  const [pista, setPista] = useState(false);
  useEffect(() => {
    if (!pista) return;
    const tm = setTimeout(() => setPista(false), 2000);
    return () => clearTimeout(tm);
  }, [pista]);

  /* dirección y aviso de salida: el aviso va en la raíz, no dentro de la barra (I6) */
  const [dir, setDir] = useState(`${tarea.sitio}/entregues/lab8`);
  const [salir, setSalir] = useState<string | null>(null);

  const paso = real ? estadoWeb(tarea) : tarea.paso_actual?.frase ?? tarea.titulo;
  const linea2 =
    tomando === "confirmando"
      ? "Tomando el control…"
      : sinConexion
        ? "Sin conexión"
        : tu
          ? "Tú tienes el control"
          : nadie
            ? "Nadie tiene el control"
            : viva
              ? paso
              : estadoTarjeta(tarea).titulo;

  const detener = () => {
    if (real) {
      void real.parar(tarea.id).catch(() => Alert.alert("No he podido detener la tarea", "Comprueba la conexión y vuelve a intentarlo."));
      return;
    }
    n.parar(tarea.id);
    nav.goBack();
  };

  const alto = fotograma ? (W * fotograma.alto) / fotograma.ancho : (W * 3) / 4;
  const pasoVoz = paso.replace(/…$/, "").toLowerCase();

  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <StatusBar style="light" />
      {/* barra superior: siempre oscura, en los dos modos */}
      <View style={{ backgroundColor: BARRA_OSCURA.bg, paddingTop: ins.top }}>
        <View style={{ height: 56, flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 12 }}>
          <BotonBarra n="close" label="Volver al chat" onPress={() => nav.goBack()} />
          <View style={{ flex: 1, minWidth: 0 }} accessible accessibilityLabel={`${real ? "Sesión de la secre" : "En tu ordenador"}, ${tarea.sitio}. ${linea2}`}>
            <Text numberOfLines={1} style={[F.nota, { color: BARRA_OSCURA.t2 }]}>
              {real ? "Sesión de la secre" : "En tu ordenador"} · {tarea.sitio}
            </Text>
            <Text accessibilityLiveRegion="polite" numberOfLines={1} maxFontSizeMultiplier={1.3} style={[F.apoyoM, { color: BARRA_OSCURA.t1 }]}>
              {linea2}
            </Text>
          </View>
          {tu ? (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Devolver el control a la secre"
              onPress={devolver}
              hitSlop={2}
              style={({ pressed }) => ({ width: 92, height: 42, borderRadius: 21, backgroundColor: t.btn1, alignItems: "center", justifyContent: "center", opacity: pressed ? 0.85 : 1 })}
            >
              <Text maxFontSizeMultiplier={1.2} style={{ color: t.btn1T, fontSize: 15, lineHeight: 20, fontWeight: "600" }}>Devolver</Text>
            </Pressable>
          ) : null}
          {viva ? (
            <BotonBarra
              n="more"
              label="Más opciones"
              refVista={masRef}
              onPress={() => menu(masRef, [{ label: "Detener tarea", icono: "stop", peligro: true }], (i) => i === 0 && detener())}
            />
          ) : (
            <View style={{ width: 36 }} />
          )}
        </View>
        {tu ? <BarraDirecciones sitio={tarea.sitio} dir={dir} setDir={setDir} onSalir={setSalir} /> : null}
      </View>

      {real ? <SesionWeb key={tarea.id} tarea={tarea} foto={fotograma} /> : <>
      {!enVivo && viva ? (
        <View style={{ flexDirection: "row", gap: 10, alignItems: "flex-start", padding: 12, backgroundColor: t.card }}>
          <View style={{ paddingHorizontal: 8, paddingVertical: 2, borderRadius: 999, backgroundColor: t.accSoft }}>
            <Text style={[F.nota, { color: t.acc, fontWeight: "600" }]}>Pronto</Text>
          </View>
          <Text style={[F.nota, { color: t.t2, flex: 1 }]}>Por ahora ves la imagen del último paso. El directo y tomar el control llegan en otra versión.</Text>
        </View>
      ) : null}

      {sinConexion ? (
        <Centro
          ilus="desconectado"
          titulo="No hay conexión con tu ordenador"
          texto={`La secre no navega hasta que vuelva.${s.conexion.estado === "sin_conexion" ? ` Última señal a las ${new Date(s.conexion.desde).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" })}.` : ""}`}
          boton={{ t: "Reintentar", onPress: n.reintentarConexion }}
        />
      ) : tu ? (
        <ModoTu tarea={tarea} f={fotograma} />
      ) : (
        <Pressable
          accessibilityRole="image"
          accessibilityLabel={
            fotograma?.sensible ? "Pantalla oculta mientras la secre la usa" : fotograma ? `La secre en ${tarea.sitio}: ${pasoVoz}` : "Todavía no hay imagen de tu ordenador"
          }
          accessibilityHint={conduce && enVivo ? "Toma el control para usarla" : undefined}
          onPress={() => conduce && enVivo && setPista(true)}
          style={{ width: W, height: Math.min(alto, (W * 4) / 3), backgroundColor: t.quote }}
        >
          <ImagenFotograma f={viva ? fotograma : null} ancho={W} alto={Math.min(alto, (W * 4) / 3)} conduce={conduce && enVivo} enVivo={enVivo} />
          {pista ? (
            <View pointerEvents="none" style={{ position: "absolute", left: 0, right: 0, bottom: 12, alignItems: "center" }}>
              <View style={{ paddingHorizontal: 14, paddingVertical: 8, borderRadius: 999, backgroundColor: t.veil }}>
                <Text style={[F.apoyoM, { color: t.t1 }]}>Toma el control para usarla</Text>
              </View>
            </View>
          ) : null}
        </Pressable>
      )}

      </>}
      {conduce && !sinConexion && enVivo ? (
        <AvisoInferior
          abajo={Math.max(ins.bottom, 12) + 8}
          tarea={tarea}
          off={tomando !== "no" || bloqueoHasta > 0}
          sub={primeraDevolucion ? "Devolver no aprueba nada" : undefined}
          onTomar={tomar}
        />
      ) : null}

      {nadie && !sinConexion ? (
        <View style={{ position: "absolute", left: 12, right: 12, bottom: Math.max(ins.bottom, 12) + 8 }}>
          <Tarjeta style={SOMBRA.e3}>
            <View style={{ flexDirection: "row", gap: 10, alignItems: "center" }}>
              <View style={{ width: 38, height: 38, borderRadius: 19, backgroundColor: t.faceBg, overflow: "hidden" }}>
                <SecreAnimada pose="esperandote" size={38} />
              </View>
              <View style={{ flex: 1 }}>
                <Text style={[F.cuerpoM, { color: t.t1 }]}>¿Sigo yo?</Text>
                <Text style={[F.nota, { color: t.t2 }]}>Tu permiso de control caducó. Mientras, la tarea no avanza.</Text>
              </View>
            </View>
            <View style={{ flexDirection: "row", gap: 10, marginTop: 12 }}>
              <Boton compacto disabled={tomando !== "no" || !tarea.capacidades.tomar_control} onPress={tomar}>
                Lo hago yo
              </Boton>
              <Boton compacto tipo="pri" onPress={() => n.seguirNaru(tarea.id)}>
                Sí, sigue
              </Boton>
            </View>
          </Tarjeta>
        </View>
      ) : null}

      {salir ? (
        <View style={{ position: "absolute", left: 12, right: 12, top: ins.top + 112, zIndex: 40 }}>
          <Tarjeta style={SOMBRA.e3}>
            <Text accessibilityRole="header" style={[F.cuerpoM, { color: t.t1 }]}>
              Vas a salir de {tarea.sitio}
            </Text>
            <Text style={[F.apoyo, { color: t.t2, marginTop: 4 }]}>Vas a abrir {salir}. Fuera de la tarea, la secre no sabe qué hay.</Text>
            <View style={{ flexDirection: "row", gap: 10, marginTop: 12 }}>
              <Boton
                compacto
                onPress={() => {
                  setDir(`${tarea.sitio}/entregues/lab8`);
                  setSalir(null);
                }}
              >
                Quedarme
              </Boton>
              <Boton compacto tipo="pri" onPress={() => setSalir(null)}>
                Salir
              </Boton>
            </View>
          </Tarjeta>
        </View>
      ) : null}

      {tomando === "faceid" ? (
        <HojaFaceID
          abajo={Math.max(ins.bottom, 12) + 8}
          onCancelar={() => setTomando("no")}
          onOk={() => setTomando("confirmando")}
        />
      ) : null}
    </View>
  );
}

/** Hoja simulada de Face ID: Expo Go en el simulador no tiene Face ID configurado. */
function HojaFaceID({ abajo, onCancelar, onOk }: { abajo: number; onCancelar: () => void; onOk: () => void }) {
  const t = useTema();
  return (
    <View style={{ position: "absolute", left: 12, right: 12, bottom: abajo }}>
      <Tarjeta style={[SOMBRA.e3, { alignItems: "center" }]}>
        <Baldosa n="faceid" size={48} color={t.acc} />
        <Text accessibilityRole="header" style={[F.cuerpoM, { color: t.t1, marginTop: 10 }]}>
          Confirma que eres tú
        </Text>
        <Text style={[F.apoyo, { color: t.t2, marginTop: 4, textAlign: "center" }]}>Esta tarea usa tus cuentas. Face ID antes de tomar el control.</Text>
        <View style={{ flexDirection: "row", gap: 10, marginTop: 14, alignSelf: "stretch" }}>
          <Boton compacto onPress={onCancelar}>
            Cancelar
          </Boton>
          <Boton compacto tipo="pri" onPress={onOk}>
            Usar Face ID
          </Boton>
        </View>
      </Tarjeta>
    </View>
  );
}

/** Barra de direcciones del modo tú: atrás, adelante, dirección y recargar. */
function BarraDirecciones({ sitio, dir, setDir, onSalir }: { sitio: string; dir: string; setDir: (d: string) => void; onSalir: (host: string) => void }) {
  return (
    <>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 4, paddingHorizontal: 8, paddingBottom: 8 }}>
        <BotonBarra n="back" label="Atrás" onPress={() => {}} plano />
        <BotonBarra n="chev" label="Adelante" onPress={() => {}} plano />
        <TextInput
          value={dir}
          onChangeText={setDir}
          autoCapitalize="none"
          autoCorrect={false}
          keyboardType="url"
          returnKeyType="go"
          selectTextOnFocus
          accessibilityLabel="Dirección"
          maxFontSizeMultiplier={1.3}
          onSubmitEditing={() => {
            if (!dentroDelDominio(dir, sitio)) onSalir(hostDe(dir) ?? dir);
          }}
          style={{ flex: 1, height: 36, borderRadius: 18, backgroundColor: BARRA_OSCURA.boton, color: BARRA_OSCURA.t1, paddingHorizontal: 14, fontSize: 15 }}
        />
        <BotonBarra n="retry" label="Recargar" onPress={() => {}} plano />
      </View>
    </>
  );
}

/**
 * Modo tú: la página en su versión móvil. Cada toque deja un círculo hasta el fotograma nuevo; los
 * botones irreversibles abren antes la tarjeta de resumen; lo sensible se destapa tocando la tapa.
 */
function ModoTu({ tarea, f }: { tarea: Tarea; f: Fotograma | null }) {
  const t = useTema();
  const ins = useSafeAreaInsets();
  const n = useAccionesNavegador();
  const { aprobaciones } = useChat();
  const quieto = useReducedMotion();
  const [area, setArea] = useState({ w: 0, h: 0 });
  const [circulos, setCirculos] = useState<{ id: number; x: number; y: number }[]>([]);
  const [resumen, setResumen] = useState<Objetivo | null>(null);
  const [destapado, setDestapado] = useState(false);
  const [aviso, setAviso] = useState<string | null>(null);
  const [texto, setTexto] = useState("");
  const [teclado, setTeclado] = useState(0);
  const sig = useRef(1);
  // La tapa vuelve solo al cambiar de página o si la página pasa a ser sensible, no con cada fotograma (I1).
  useEffect(() => setDestapado(false), [f?.url, f?.sensible]);
  useEffect(() => {
    const a = Keyboard.addListener("keyboardWillShow", (e) => setTeclado(e.endCoordinates.height));
    const b = Keyboard.addListener("keyboardWillHide", () => setTeclado(0));
    return () => {
      a.remove();
      b.remove();
    };
  }, []);
  useEffect(() => {
    if (!aviso) return;
    const tm = setTimeout(() => setAviso(null), 2500);
    return () => clearTimeout(tm);
  }, [aviso]);

  const fuente = f ? fuenteFotograma(f.url, f.cabeceras) : null;
  const ratio = f ? f.ancho / f.alto : 3 / 4;
  const w = area.w && area.h ? Math.min(area.w, area.h * ratio) : 0;
  const h = w / ratio;
  const objetivos = f ? n.objetivos(f) : [];
  const tapa = !!f?.sensible && !destapado;

  const tocar = (x: number, y: number) => {
    const fx = x / w;
    const fy = y / h;
    const o = objetivos.find((b) => fx >= b.x && fx <= b.x + b.w && fy >= b.y && fy <= b.y + b.h);
    if (o) {
      Keyboard.dismiss();
      return setResumen(o);
    }
    const id = sig.current++;
    setCirculos((c) => [...c, { id, x, y }]);
    // Demo: el fotograma nuevo llega en ~1,2 s y el círculo se va.
    setTimeout(() => setCirculos((c) => c.filter((k) => k.id !== id)), 1200);
  };
  const idAp = resumen ? idAprobacion(resumen.aprobacion) : null;
  const ap = idAp ? aprobaciones[idAp] : null;

  return (
    <View style={{ flex: 1 }}>
      <View style={{ flex: 1, alignItems: "center" }} onLayout={(e) => setArea({ w: e.nativeEvent.layout.width, h: e.nativeEvent.layout.height })}>
        {w ? (
          <View style={{ width: w, height: h, backgroundColor: t.quote }}>
            {fuente && !tapa ? (
              <Pressable
                accessibilityRole="image"
                accessibilityLabel={`Página de ${tarea.sitio} en tu ordenador`}
                accessibilityHint="El control remoto no funciona con VoiceOver. Devuelve el control y pídeselo a la secre en el chat."
                onPress={(e) => tocar(e.nativeEvent.locationX, e.nativeEvent.locationY)}
                style={{ width: w, height: h }}
              >
                <Image source={fuente} style={{ width: w, height: h }} contentFit="contain" cachePolicy="none" />
                {circulos.map((c) => (
                  <Circulo key={c.id} x={c.x} y={c.y} quieto={quieto} />
                ))}
              </Pressable>
            ) : tapa ? (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="Pantalla sensible. Toca para verla; no se guarda."
                onPress={() => setDestapado(true)}
                style={{ flex: 1, alignItems: "center", justifyContent: "center", gap: 8, paddingHorizontal: 32 }}
              >
                <Icono n="lock" size={28} color={t.t2} />
                <Text style={[F.apoyoM, { color: t.t1, textAlign: "center" }]}>Pantalla sensible</Text>
                <Text style={[F.nota, { color: t.t2, textAlign: "center" }]}>Toca para verla. No se guarda.</Text>
              </Pressable>
            ) : null}
          </View>
        ) : null}
      </View>

      {/* campo nativo sobre el teclado: manda el texto entero a la página */}
      <View style={{ paddingHorizontal: 12, paddingTop: 8, paddingBottom: teclado ? teclado + 8 : Math.max(ins.bottom, 12), backgroundColor: t.bg }}>
        {aviso ? (
          <Text accessibilityLiveRegion="polite" style={[F.nota, { color: t.t2, marginBottom: 6, marginHorizontal: 4 }]}>
            {aviso}
          </Text>
        ) : null}
        <View style={{ flexDirection: "row", gap: 8, alignItems: "center" }}>
          <TextInput
            value={texto}
            onChangeText={setTexto}
            placeholder="Escribe para la página"
            placeholderTextColor={t.t3}
            accessibilityLabel="Texto para la página"
            autoCorrect={false}
            style={{ flex: 1, minHeight: 40, borderRadius: R.compositor, backgroundColor: t.btn2, color: t.t1, paddingHorizontal: 14, fontSize: 16 }}
          />
          <Boton
            compacto
            tipo="pri"
            disabled={!texto.trim()}
            style={{ flex: 0 }}
            onPress={() => {
              setTexto("");
              setAviso("Enviado a la página");
            }}
          >
            Enviar a la página
          </Boton>
        </View>
        <View style={{ flexDirection: "row", flexWrap: "wrap", alignItems: "center", columnGap: 6, rowGap: 2, marginTop: 2, marginHorizontal: 4 }}>
          <Icono n="key" size={14} color={t.t2} />
          <Text style={[F.nota, { color: t.t2 }]}>Las contraseñas no van aquí.</Text>
          <Enlace
            onPress={() => {
              n.pedirSecreto(tarea.id);
            }}
          >
            Usar la tarjeta de secreto
          </Enlace>
        </View>
      </View>

      {/* tus toques sobre lo irreversible pasan antes por la misma tarjeta que una aprobación */}
      {resumen && ap ? (
        <View style={{ position: "absolute", left: 12, right: 12, bottom: Math.max(ins.bottom, 12) + 8 }}>
          <Tarjeta style={SOMBRA.e3}>
            <Text style={[F.nota, { color: t.t2, marginBottom: 6 }]}>Antes de tocar «{resumen.etiqueta}»</Text>
            <View style={{ flexDirection: "row", gap: 12, alignItems: "flex-start" }}>
              <Baldosa n={ap.icono} />
              <View style={{ flex: 1 }}>
                <Text style={[F.cuerpoM, { color: t.t1 }]}>{ap.titulo}</Text>
                <Text style={[F.apoyo, { color: t.t2, marginTop: 2 }]}>{ap.sub}</Text>
              </View>
            </View>
            <View style={{ flexDirection: "row", gap: 6, alignItems: "center", marginTop: 8 }}>
              <Icono n="globe" size={16} color={t.t2} />
              <Text style={[F.nota, { color: t.t2, flex: 1 }]}>Destino: {tarea.sitio} · no se puede deshacer en la página</Text>
            </View>
            <View style={{ flexDirection: "row", gap: 10, marginTop: 14 }}>
              <Boton compacto onPress={() => setResumen(null)}>
                {ap.no}
              </Boton>
              <Boton
                compacto
                tipo="pri"
                onPress={() => {
                  n.dejarRecibo(`${ap.titulo} en ${tarea.sitio}`);
                  setResumen(null);
                  setAviso("Hecho. Queda el recibo en tu actividad.");
                }}
              >
                {ap.si}
              </Boton>
            </View>
          </Tarjeta>
        </View>
      ) : null}
    </View>
  );
}

/** Círculo de pulsación hasta que llega el fotograma nuevo; sin latido con «reducir movimiento». */
function Circulo({ x, y, quieto }: { x: number; y: number; quieto: boolean }) {
  const t = useTema();
  const s = useSharedValue(quieto ? 1 : 0.6);
  useEffect(() => {
    if (!quieto) s.value = withTiming(1, { duration: 250 });
  }, [s, quieto]);
  const st = useAnimatedStyle(() => ({ transform: [{ scale: s.value }] }));
  return (
    <Animated.View
      pointerEvents="none"
      style={[{ position: "absolute", left: x - 18, top: y - 18, width: 36, height: 36, borderRadius: 18, borderWidth: 2, borderColor: t.btn1, backgroundColor: t.accSoft }, st]}
    />
  );
}

function BotonBarra({
  n,
  label,
  onPress,
  refVista,
  plano,
}: {
  n: NombreIcono;
  label: string;
  onPress: () => void;
  refVista?: React.RefObject<VistaRef | null>;
  plano?: boolean;
}) {
  return (
    <Pressable
      ref={refVista}
      accessibilityRole="button"
      accessibilityLabel={label}
      hitSlop={4}
      onPress={onPress}
      style={({ pressed }) => ({
        width: 36,
        height: 36,
        borderRadius: 18,
        backgroundColor: plano ? "transparent" : BARRA_OSCURA.boton,
        alignItems: "center",
        justifyContent: "center",
        opacity: pressed ? 0.8 : 1,
      })}
    >
      <Icono n={n} size={20} color={BARRA_OSCURA.t1} />
    </Pressable>
  );
}

function Centro({ ilus, titulo, texto, boton }: { ilus: "desconectado" | "portatil"; titulo: string; texto: string; boton?: { t: string; onPress: () => void } }) {
  const t = useTema();
  return (
    <View style={{ flex: 1, alignItems: "center", justifyContent: "center", paddingHorizontal: 32, paddingBottom: 80 }}>
      <Ilus n={ilus} size={96} />
      <Text accessibilityRole="header" style={[F.cuerpoM, { color: t.t1, marginTop: 14, textAlign: "center" }]}>
        {titulo}
      </Text>
      <Text style={[F.apoyo, { color: t.t2, marginTop: 4, textAlign: "center" }]}>{texto}</Text>
      {boton ? (
        <View style={{ flexDirection: "row", marginTop: 18, width: 200 }}>
          <Boton tipo="pri" icono="retry" onPress={boton.onPress}>
            {boton.t}
          </Boton>
        </View>
      ) : null}
    </View>
  );
}

/** Fotograma con su tapa si es sensible, al 60 % con «Hace 12 s» si es viejo, y el punto del cursor. */
function ImagenFotograma({
  f,
  ancho,
  alto,
  conduce,
  enVivo,
}: {
  f: Fotograma | null;
  ancho: number;
  alto: number;
  conduce: boolean;
  enVivo: boolean;
}) {
  const t = useTema();
  // Lee el reloj para «Hace 12 s»; nada más de la pantalla lo hace (I7).
  const ahora = useAhora();
  if (!f)
    return (
      <View style={{ flex: 1, alignItems: "center", justifyContent: "center", gap: 10 }}>
        <Ilus n="portatil" size={96} />
        <Text style={[F.apoyo, { color: t.t2 }]}>Todavía no hay imagen de tu ordenador</Text>
      </View>
    );
  if (f.sensible || !f.url)
    return (
      <View style={{ flex: 1, alignItems: "center", justifyContent: "center", gap: 8, paddingHorizontal: 32 }}>
        <Icono n="lock" size={28} color={t.t2} />
        <Text style={[F.apoyoM, { color: t.t2, textAlign: "center" }]}>Pantalla oculta mientras la secre la usa</Text>
      </View>
    );
  const fr = frescuraReal(f, ahora, enVivo);
  const directo = fr.directo;
  const fuente = fuenteFotograma(f.url, f.cabeceras);
  return (
    <>
      {fuente ? <Image source={fuente} style={{ width: ancho, height: alto, opacity: fr.directo || !enVivo ? 1 : 0.6 }} contentFit="contain" cachePolicy="none" /> : null}
      {conduce && f.cursor && directo ? <PuntoCursor key={f.id} x={f.cursor.x * ancho} y={f.cursor.y * alto} /> : null}
      {f.tomado ? (
        <View
          style={{
            position: "absolute",
            top: 10,
            left: 10,
            flexDirection: "row",
            alignItems: "center",
            gap: 5,
            paddingHorizontal: 10,
            paddingVertical: 4,
            borderRadius: 999,
            backgroundColor: t.veil,
          }}
        >
          {directo ? <View style={{ width: 6, height: 6, borderRadius: 3, backgroundColor: t.acc }} /> : <Icono n="clock" size={14} color={t.t2} />}
          <Text accessibilityLiveRegion="polite" style={[F.nota, { color: t.t1, fontWeight: "500" }]}>
            {fr.texto}
          </Text>
        </View>
      ) : null}
    </>
  );
}

/** Punto de 12 pt en el acento con halo, en el último clic. Se desvanece en 1,5 s; fijo con «reducir movimiento». */
function PuntoCursor({ x, y }: { x: number; y: number }) {
  const t = useTema();
  const quieto = useReducedMotion();
  const op = useSharedValue(1);
  useEffect(() => {
    op.value = 1;
    if (!quieto) op.value = withTiming(0, { duration: 1500 });
  }, [op, quieto]);
  const st = useAnimatedStyle(() => ({ opacity: op.value }));
  return (
    <Animated.View
      pointerEvents="none"
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
      style={[
        { position: "absolute", left: x - 14, top: y - 14, width: 28, height: 28, borderRadius: 14, backgroundColor: t.accSoft, alignItems: "center", justifyContent: "center" },
        st,
      ]}
    >
      <View style={{ width: 12, height: 12, borderRadius: 6, backgroundColor: t.btn1, borderWidth: 2, borderColor: t.btn1T }} />
    </Animated.View>
  );
}

/** Aviso inferior de 58 pt: Miga trabajando, «Naru usa tu ordenador» y la píldora «Tomar el control». */
function AvisoInferior({ abajo, tarea, off: ocupado, sub: subExtra, onTomar }: { abajo: number; tarea: Tarea; off: boolean; sub?: string; onTomar: () => void }) {
  const t = useTema();
  const bloqueado = !tarea.capacidades.tomar_control;
  const pide = tarea.necesidad?.tipo === "control";
  const off = bloqueado || ocupado;
  const sub = bloqueado
    ? "Espera a que la secre te pida aprobación"
    : (subExtra ?? (pide ? "Te pide el control" : tarea.necesidad ? "Te espera en el chat" : tarea.navegador === "helium" ? "Con Face ID: usa tus cuentas" : null));
  return (
    <View
      style={[
        {
          position: "absolute",
          left: 12,
          right: 12,
          bottom: abajo,
          minHeight: 58,
          borderRadius: 29,
          borderCurve: "continuous",
          backgroundColor: t.card,
          flexDirection: "row",
          alignItems: "center",
          gap: 10,
          paddingLeft: 10,
          paddingRight: 8,
          paddingVertical: 8,
        },
        SOMBRA.e3,
      ]}
    >
      <View style={{ width: 38, height: 38, borderRadius: 19, backgroundColor: t.faceBg, overflow: "hidden" }}>
        <SecreAnimada pose={tarea.necesidad ? "esperandote" : "trabajando"} size={38} />
      </View>
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.85} style={[F.apoyoM, { color: t.t1 }]}>
          La secre usa tu ordenador
        </Text>
        {sub ? (
          <Text accessibilityLiveRegion="polite" numberOfLines={2} style={[F.nota, { color: t.t2 }]}>
            {sub}
          </Text>
        ) : null}
      </View>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Tomar el control"
        accessibilityHint={bloqueado ? "Espera a que la secre te pida aprobación" : undefined}
        accessibilityState={{ disabled: off }}
        disabled={off}
        hitSlop={{ top: 1, bottom: 1 }}
        onPress={onTomar}
        style={({ pressed }) => ({
          height: 42,
          paddingHorizontal: 16,
          borderRadius: 21,
          backgroundColor: t.btn1,
          justifyContent: "center",
          opacity: off ? 0.45 : pressed ? 0.85 : 1,
        })}
      >
        <Text maxFontSizeMultiplier={1.2} style={{ color: t.btn1T, fontSize: 15, lineHeight: 20, fontWeight: "600" }}>Tomar el control</Text>
      </Pressable>
    </View>
  );
}
