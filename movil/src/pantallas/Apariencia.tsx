import { useState } from "react";
import { Pressable, Text, View } from "react-native";
import Svg, { Defs, Line, RadialGradient, Rect, Stop, LinearGradient } from "react-native-svg";

import { NOMBRE, PERSONAJE } from "../datos/demo";
import type { IdEscena } from "../datos/navegador";
import { useDemo, type Pestana, type Vacio, type VarianteChat } from "../estado/demo";
import { avisarCambioApp, DESHACER_MS } from "../estado/cambiosApp";
import { ponerCompatDemo, ponerEscenaDemo } from "../estado/ordenadorVivo";
import { useModo } from "../estado/modo";
import { useAccionesPestana } from "../estado/pestana";
import { useAccionesNavegador, useDemoNavegador, useEstadoNavegador } from "../estado/navegador";
import { useNav } from "../navegacion";
import { useApariencia, useTema } from "../tema/apariencia";
import { NOMBRE_MODO, ORDEN_MODOS } from "../tema/preferencia";
import { ElegirColorSecre } from "./ColorSecre";
import { luminancia } from "../tema/colorSecre";
import { ACENTOS, FONDOS, ORDEN_ACENTOS, ORDEN_FONDOS, R, SOMBRA, type FondoId } from "../tema/tokens";
import { F, hayLiquidGlass, Interruptor, Lista, Pulsable, SeccionH, Segmentado, Sep, Titulo, toque } from "../ui/base";
import { Icono } from "../ui/Icono";
import { SecreViva } from "../ui/Secre";
import { PaginaEmpujada } from "./comun";

function Muestra({ f, ancho }: { f: FondoId; ancho: number }) {
  const t = useTema();
  const h = 84;
  const lineas = (alfa: number, paso: number) =>
    Array.from({ length: Math.ceil((ancho + h) / paso) }, (_, i) => (
      <Line key={i} x1={i * paso - h} y1={h} x2={i * paso} y2={0} stroke="#60918E" strokeOpacity={alfa} strokeWidth={1} />
    ));
  return (
    <Svg width={ancho} height={h}>
      <Rect width={ancho} height={h} fill={t.bg} />
      {f === "olas" ? lineas(0.33, 5) : null}
      {f === "cabecera" ? (
        <>
          {lineas(0.4, 6)}
          <Defs>
            <LinearGradient id="cf" x1="0" y1="0" x2="0" y2="1">
              <Stop offset="0.55" stopColor={t.bg} stopOpacity="0" />
              <Stop offset="1" stopColor={t.bg} stopOpacity="1" />
            </LinearGradient>
          </Defs>
          <Rect width={ancho} height={h} fill="url(#cf)" />
        </>
      ) : null}
      {f === "aurora" ? (
        <>
          <Defs>
            <RadialGradient id="a1" cx="0.2" cy="1" rx="0.8" ry="0.9">
              <Stop offset="0" stopColor="#255353" stopOpacity="0.6" />
              <Stop offset="0.7" stopColor="#255353" stopOpacity="0" />
            </RadialGradient>
            <RadialGradient id="a2" cx="0.85" cy="0.1" rx="0.6" ry="0.6">
              <Stop offset="0" stopColor="#77A09A" stopOpacity="0.4" />
              <Stop offset="0.7" stopColor="#77A09A" stopOpacity="0" />
            </RadialGradient>
          </Defs>
          <Rect width={ancho} height={h} fill="url(#a1)" />
          <Rect width={ancho} height={h} fill="url(#a2)" />
        </>
      ) : null}
    </Svg>
  );
}

export function AparienciaPantalla() {
  const t = useTema();
  const { fondo, setFondo, acento, setAcento, modo, setModo, secre } = useApariencia();
  const [dice, setDice] = useState<string | null>(null);
  return (
    <PaginaEmpujada>
      <Titulo>Apariencia</Titulo>
      <SeccionH>Modo</SeccionH>
      <Segmentado
        opciones={ORDEN_MODOS.map((m) => NOMBRE_MODO[m])}
        sel={ORDEN_MODOS.indexOf(modo)}
        onChange={(i) => setModo(ORDEN_MODOS[i] ?? "sistema")}
      />
      <Text style={[F.nota, { color: t.t2, marginHorizontal: 4, marginTop: 6 }]}>
        {modo === "sistema" ? "Cambia con el iPhone." : `Siempre en modo ${NOMBRE_MODO[modo].toLowerCase()}.`}
      </Text>
      <SeccionH>Fondo</SeccionH>
      <View accessibilityRole="radiogroup" accessibilityLabel="Fondo" style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
        {ORDEN_FONDOS.map((f) => {
          const on = f === fondo;
          return (
            <Pressable
              key={f}
              accessibilityRole="radio"
              accessibilityState={{ checked: on }}
              accessibilityLabel={FONDOS[f].nombre}
              onPress={() => {
                toque();
                setFondo(f);
              }}
              style={[
                { width: "48.5%", borderRadius: R.campo, overflow: "hidden", borderWidth: 2, borderColor: on ? t.btn1 : "transparent", backgroundColor: t.card },
                t.cardShadow ? SOMBRA.e1 : null,
              ]}
            >
              <View style={{ height: 84 }}>
                <MuestraMedida f={f} />
              </View>
              <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center", paddingVertical: 8, paddingHorizontal: 10 }}>
                <Text style={[F.apoyoM, { color: t.t1 }]}>{FONDOS[f].nombre}</Text>
                {on ? <Icono n="ok" size={16} trazo={2.2} color={t.acc} /> : null}
              </View>
            </Pressable>
          );
        })}
      </View>
      <SeccionH>Color de la app</SeccionH>
      <FilaColores
        etiqueta="Color de la app"
        opciones={ORDEN_ACENTOS.map((a) => ({ id: a, nombre: ACENTOS[a].nombre, muestra: ACENTOS[a].muestra }))}
        sel={acento}
        onChange={setAcento}
      />
      <Text style={[F.nota, { color: t.t2, marginHorizontal: 4, marginTop: 6 }]}>Botones, tu burbuja, interruptores y enlaces.</Text>
      <SeccionH>Color de {NOMBRE}</SeccionH>
      <ElegirColorSecre />
      <View style={{ height: 10 }} />
      <Lista>
        <View style={{ flexDirection: "row", gap: 12, alignItems: "center", paddingVertical: 10, paddingHorizontal: 16, minHeight: 56 }}>
          <View style={{ width: 48, height: 48, borderRadius: 24, backgroundColor: t.faceBg, alignItems: "center", justifyContent: "center" }}>
            <SecreViva pose="reposo" size={42} alTocar={(n) => setDice(n >= 4 ? "¡Eh! Que me mareas." : "¡Hola! Así me ves.")} />
          </View>
          <View style={{ flex: 1 }}>
            <Text style={[F.fila, { color: t.t1 }]}>{dice ?? PERSONAJE}</Text>
            <Text style={[F.p14, { color: t.t2 }]}>
              {secre === "tinta" ? `Así se ve ${NOMBRE}: negra en claro y blanca en oscuro. Tócala o arrástrala.` : `Así se ve ${NOMBRE}, igual en claro y en oscuro. Tócala o arrástrala.`}
            </Text>
          </View>
        </View>
      </Lista>
    </PaginaEmpujada>
  );
}

/** Una fila de círculos de color, como el selector de Muse. El de dos mitades es blanco y negro. */
function FilaColores<Id extends string>({
  etiqueta,
  opciones,
  sel,
  onChange,
}: {
  etiqueta: string;
  opciones: { id: Id; nombre: string; muestra: string | [string, string] }[];
  sel: Id;
  onChange: (id: Id) => void;
}) {
  const t = useTema();
  return (
    <View
      accessibilityRole="radiogroup"
      accessibilityLabel={etiqueta}
      style={[{ flexDirection: "row", justifyContent: "space-around", paddingVertical: 6, paddingHorizontal: 3, borderRadius: R.tarjeta, backgroundColor: t.card }, t.cardShadow ? SOMBRA.e1 : null]}
    >
      {opciones.map(({ id, nombre, muestra: m }) => {
        const on = id === sel;
        return (
          <Pressable
            key={id}
            accessibilityRole="radio"
            accessibilityLabel={nombre}
            accessibilityState={{ checked: on }}
            onPress={() => {
              toque();
              onChange(id);
            }}
            style={{ width: 40, height: 44, borderRadius: 22, alignItems: "center", justifyContent: "center", borderWidth: on ? 2 : 0, borderColor: t.t1 }}
          >
            <View style={{ width: 30, height: 30, borderRadius: 15, overflow: "hidden", alignItems: "center", justifyContent: "center", borderWidth: 1, borderColor: "rgba(127,127,127,0.35)", backgroundColor: typeof m === "string" ? m : undefined, flexDirection: "row" }}>
              {typeof m !== "string" ? (
                <>
                  <View style={{ flex: 1, alignSelf: "stretch", backgroundColor: m[0] }} />
                  <View style={{ flex: 1, alignSelf: "stretch", backgroundColor: m[1] }} />
                </>
              ) : null}
              {on ? (
                <View style={{ position: "absolute" }}>
                  <Icono n="ok" size={16} trazo={2.4} color={typeof m !== "string" ? "#888888" : luminancia(m) > 0.5 ? "#111112" : "#FFFFFF"} />
                </View>
              ) : null}
            </View>
          </Pressable>
        );
      })}
    </View>
  );
}

function MuestraMedida({ f }: { f: FondoId }) {
  const [w, setW] = useState(0);
  return (
    <View style={{ flex: 1 }} onLayout={(e) => setW(e.nativeEvent.layout.width)}>
      {w ? <Muestra f={f} ancho={w} /> : null}
    </View>
  );
}

/* ---------- menú oculto de demo: los estados del selector de la v7 ---------- */

type Entrada = { t: string; sub?: string; ir: () => void };

export function DemoPantalla() {
  const t = useTema();
  const nav = useNav();
  const ap = useApariencia();
  const d = useDemo();
  const { setPestana } = useAccionesPestana();
  const modo = useModo();
  const n = useDemoNavegador();
  const enVivo = useEstadoNavegador().capacidades.navegador_en_vivo;
  const { setNavegadorEnVivo } = useAccionesNavegador();
  /** Salta a una escena del navegador y la deja quieta; `abrir` abre además la pantalla Navegador. */
  const alNavegador = (id: IdEscena, reproducir = false, abrir?: "tarea" | "cola") => () => {
    d.setVariante("navegador");
    setPestana("chat");
    n.ir(id, reproducir);
    nav.navigate("Principal");
    if (abrir) setTimeout(() => nav.navigate("Navegador", { tarea: abrir === "cola" ? n.ids.cola : n.ids.tarea }), 350);
  };
  const alChat = (v: VarianteChat) => () => {
    d.setVariante(v);
    setPestana("chat");
    nav.navigate("Principal");
  };
  const aPestana = (p: Pestana, cambio?: () => void) => () => {
    cambio?.();
    setPestana(p);
    nav.navigate("Principal");
  };
  const vacio = (v: Vacio, p: Pestana) => aPestana(p, () => d.setVacio(v, true));
  const grupos: [string, Entrada[]][] = [
    [
      "Chat",
      [
        { t: "Chat normal", sub: "Mazo, secreto y GitHub", ir: alChat("normal") },
        { t: "Escribiendo", sub: "Estado en la píldora y anillo", ir: alChat("escribiendo") },
        { t: "Sin conexión", sub: "Mensaje no enviado y ordenador caído", ir: alChat("sinconexion") },
        { t: "Secreto cancelado o inválido", ir: alChat("secreto") },
        { t: "Compositor largo", ir: alChat("compositor") },
        { t: "Finales de aprobación", ir: alChat("finales") },
        {
          t: "Editor del correo",
          ir: () => {
            alChat("normal")();
            setTimeout(() => nav.navigate("Editor", { id: "aprns" }), 350);
          },
        },
      ],
    ],
    [
      "Navegador en tu ordenador · chat",
      [
        { t: "Reproducir el guion", sub: "Del campus a la tarea en cola; se para en la aprobación", ir: alNavegador("abriendo", true) },
        ...n.escenas.map((e) => ({ t: e.nombre, sub: e.sub, ir: alNavegador(e.id) })),
      ],
    ],
    [
      "Navegador en tu ordenador · pantalla",
      [
        { t: "La secre conduce", sub: "En directo, con el punto del cursor", ir: alNavegador("asignatura", false, "tarea") },
        { t: "Pantalla oculta", sub: "Fotograma sensible", ir: alNavegador("secreto", false, "tarea") },
        { t: "«Hace 12 s»", sub: "Última imagen al 60 %", ir: alNavegador("antiguo", false, "tarea") },
        { t: "Te pide el control", ir: alNavegador("control", false, "tarea") },
        { t: "Control bloqueado", sub: "«Espera a que la secre te pida aprobación»", ir: alNavegador("compromiso", false, "tarea") },
        { t: "Sin conexión con tu ordenador", sub: "Con «Reintentar»", ir: alNavegador("sinconexion", false, "tarea") },
        { t: "Sin fotograma", sub: "La tarea de las notas recién empezada", ir: alNavegador("siguiente", false, "cola") },
        { t: "Tomar el control con Face ID", sub: "Tarea en tus cuentas: pulsa «Tomar el control»", ir: alNavegador("control_helium", false, "tarea") },
        { t: "Tú conduces", sub: "Dirección, toques, «Entregar» y «Devolver»", ir: alNavegador("tu", false, "tarea") },
        { t: "Tú conduces · pantalla sensible", sub: "Toca la tapa para destaparla", ir: alNavegador("tu_sensible", false, "tarea") },
        { t: "Nadie tiene el control", sub: "«¿Sigo yo?»", ir: alNavegador("nadie", false, "tarea") },
      ],
    ],
    [
      "Live Activity del navegador",
      [
        { t: "Trabajando", sub: "La cara fija, parar y anillo", ir: () => nav.navigate("LiveActivity", { navegador: "trabajando" }) },
        { t: "Te necesito", sub: "Con «Abrir»", ir: () => nav.navigate("LiveActivity", { navegador: "esperandote" }) },
        { t: "Hecha", sub: "Check y se cierra a los 4 s", ir: () => nav.navigate("LiveActivity", { navegador: "hecha" }) },
      ],
    ],
    [
      "lasecre",
      [
        { t: "Bienvenida", sub: "Lo primero que se ve sin emparejar; toca el recuadro del escáner para leer el QR", ir: () => nav.navigate("Entrada", { escena: "inicio" }) },
        { t: "Escáner", sub: "Sin cámara: el recuadro simula la lectura", ir: () => nav.navigate("Entrada", { escena: "escaner" }) },
        { t: "Escáner sin permiso", sub: "Con «Abrir Ajustes», el enlace y el código", ir: () => nav.navigate("Entrada", { escena: "sin_permiso" }) },
        { t: "Emparejar con un código", sub: "La dirección y el código, o el enlace", ir: () => nav.navigate("Entrada", { escena: "codigo" }) },
        { t: "Emparejar: Tailscale apagado", sub: "Con «Abrir Tailscale» y «Reintentar»", ir: () => nav.navigate("Entrada", { escena: "sin_red" }) },
        { t: "Emparejar: código caducado", sub: "Con el comando para sacar otro", ir: () => nav.navigate("Entrada", { escena: "caducado" }) },
        { t: "Onboarding: elegir el modelo", sub: "Desde el principio, hasta el chat", ir: () => nav.navigate("Onboarding", { escena: "inicio" }) },
        { t: "Onboarding: herramientas", sub: "Google abre la hoja de Composio y pregunta dos veces", ir: () => nav.navigate("Onboarding", { escena: "herramientas" }) },
        { t: "Onboarding: una herramienta falla", sub: "Con «Pegar la clave a mano»", ir: () => nav.navigate("Onboarding", { escena: "fallo" }) },
        { t: "Onboarding: listo para empezar", sub: "Google conectado y «Empezar» encendido", ir: () => nav.navigate("Onboarding", { escena: "listo" }) },
        { t: "Onboarding: cargando", sub: "El servidor tarda", ir: () => nav.navigate("Onboarding", { escena: "cargando" }) },
        { t: "Onboarding: sin conexión", sub: "Con «Abrir Tailscale» y «Reintentar»", ir: () => nav.navigate("Onboarding", { escena: "sin_red" }) },
        { t: "Onboarding: sin herramientas", sub: "El servidor no ofrece ninguna", ir: () => nav.navigate("Onboarding", { escena: "vacio" }) },
        { t: "Ordenador: todo bien", sub: "Configuración con la secre, el modelo y las conexiones en marcha", ir: () => (ponerEscenaDemo("bien"), nav.navigate("Configuracion")) },
        { t: "Ordenador: modelo de respaldo", sub: "Funciona, con un aviso", ir: () => (ponerEscenaDemo("respaldo"), nav.navigate("Configuracion")) },
        { t: "Ordenador: algo falla", sub: "La secre no da señales y el correo no responde; con «Reconectar»", ir: () => (ponerEscenaDemo("caida"), nav.navigate("Configuracion")) },
        { t: "Actualizar", sub: "Versión, buscar, instalar y canal", ir: () => (ponerCompatDemo(null), nav.navigate("Actualizar")) },
        { t: "Tu ordenador tiene que actualizarse", sub: "La app habla una API más nueva", ir: () => (ponerCompatDemo("actualizar_ordenador"), nav.navigate("Actualizar")) },
        { t: "Hay que actualizar la app", sub: "El ordenador va por delante; hay OTA", ir: () => (ponerCompatDemo("actualizar_app"), nav.navigate("Actualizar")) },
        { t: "Actualiza la app en TestFlight", sub: "Hace falta una build nueva", ir: () => (ponerCompatDemo("testflight"), nav.navigate("Actualizar")) },
        {
          t: "La secre cambia algo",
          sub: "Sube «Bits semanales» a Para ti, con «Deshacer»",
          ir: () => {
            aPestana("bandeja")();
            setTimeout(
              () => avisarCambioApp({ id: `demo-subir-${Date.now()}`, que: "avisos", texto: "He subido «Bits semanales» a Para ti, como me pediste.", deshacer: true, caduca: Date.now() + DESHACER_MS }),
              700,
            );
          },
        },
      ],
    ],
    [
      "Conexiones",
      [
        { t: "Conexiones", sub: "Ordenadores, Cuentas, Credenciales y Permisos", ir: () => nav.navigate("Conexiones") },
        { t: "Ficha del ordenador", sub: "Nombre, enlace, navegadores y sesión", ir: () => nav.navigate("Ordenador") },
        { t: "Añadir contraseña", sub: "Hoja de secreto", ir: () => nav.navigate("Secreto", {}) },
        { t: "Iniciar sesión en el campus", sub: "La pieza de secreto en el chat", ir: alChat("sesion") },
      ],
    ],
    [
      "Listas",
      [
        { t: "Error de fuente", sub: "No puedo leer el campus", ir: aPestana("plazos", () => d.setErrorFuente(true)) },
        { t: "Bandeja vacía", ir: vacio("bandeja", "bandeja") },
        { t: "Ideas vacía", ir: vacio("ideas", "ideas") },
        { t: "Plazos vacío", ir: vacio("plazos", "plazos") },
        { t: "Espacios vacío", ir: vacio("espacios", "espacios") },
      ],
    ],
    [
      "Pantallas",
      [
        { t: "Actividad", ir: () => nav.navigate("Actividad") },
        { t: "Antes de llamar", ir: () => nav.navigate("Previa", { demo: true }) },
        { t: "Llamada", ir: () => nav.navigate("Llamada", { demo: true }) },
        { t: "Live Activity", sub: "Vista previa de la pantalla bloqueada", ir: () => nav.navigate("LiveActivity") },
      ],
    ],
  ];
  return (
    <PaginaEmpujada>
      <Titulo>Demo</Titulo>
      <Text style={[F.nota, { color: t.t2, marginHorizontal: 4, marginTop: -6 }]}>
        Estados del selector de la v7. Nada de esto toca datos reales.
      </Text>
      <SeccionH>Datos</SeccionH>
      <Lista>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingVertical: 10, paddingHorizontal: 16, minHeight: 52 }}>
          <View style={{ flex: 1 }}>
            <Text style={[F.fila, { color: t.t1 }]}>Datos de demostración</Text>
            <Text style={[F.p14, { color: t.t2 }]}>
              {modo.demo ? "La app de la demo, sin hablar con tu máquina" : "Apagado: los datos son los de tu máquina"}
            </Text>
          </View>
          <Interruptor
            on={modo.demo}
            label="Datos de demostración"
            onChange={(v) => {
              d.reiniciar();
              setPestana("chat");
              modo.setDemo(v);
            }}
          />
        </View>
      </Lista>
      <SeccionH>Navegador en vivo (capacidades.navegador_en_vivo)</SeccionH>
      <Segmentado
        opciones={["En vivo", "Pronto (v1)"]}
        sel={enVivo ? 0 : 1}
        onChange={(i) => setNavegadorEnVivo(i === 0)}
      />
      <SeccionH>Cristal</SeccionH>
      <Segmentado
        opciones={[hayLiquidGlass() ? "Liquid Glass" : "Liquid Glass (no hay)", "Material de Muse"]}
        sel={ap.cristal === "liquido" ? 0 : 1}
        onChange={(i) => ap.setCristal(i === 0 ? "liquido" : "muse")}
      />
      {grupos.map(([g, items]) => (
        <View key={g}>
          <SeccionH>{g}</SeccionH>
          <Lista>
            {items.map((it, i) => (
              <View key={it.t}>
                {i ? <Sep izq={16} /> : null}
                <Pulsable onPress={it.ir} style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingVertical: 10, paddingHorizontal: 16, minHeight: 52 }}>
                  <View style={{ flex: 1 }}>
                    <Text style={[F.fila, { color: t.t1 }]}>{it.t}</Text>
                    {it.sub ? <Text style={[F.p14, { color: t.t2 }]}>{it.sub}</Text> : null}
                  </View>
                  <Icono n="chev" size={16} color={t.t2} />
                </Pulsable>
              </View>
            ))}
          </Lista>
        </View>
      ))}
      <SeccionH>Volver al principio</SeccionH>
      <Lista>
        <Pulsable
          onPress={() => {
            d.reiniciar();
            setPestana("chat");
            nav.navigate("Principal");
          }}
          style={{ paddingVertical: 10, paddingHorizontal: 16, minHeight: 52, justifyContent: "center" }}
        >
          <Text style={[F.fila, { color: t.hot }]}>Reiniciar la demo</Text>
          <Text style={[F.p14, { color: t.t2 }]}>Vuelven las tres aprobaciones, el secreto y las listas llenas</Text>
        </Pulsable>
      </Lista>
    </PaginaEmpujada>
  );
}
