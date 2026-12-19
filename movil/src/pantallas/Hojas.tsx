import { estadoWeb } from "../estado/navegadorReal";
import { HilosPendientes } from "./HilosPendientes";
import { useEffect, useState } from "react";
import { Keyboard, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { NOMBRE, NOMBRE_TITULO, type IdAprobacion } from "../datos/demo";
import type { EstadoTarea, Tarea } from "../datos/navegador";
import { capacidadesUI } from "../estado/capacidades";
import { useChat } from "../estado/chat";
import { useModo } from "../estado/modo";
import { useAhora, useCabeceraNavegador, useEstadoNavegador } from "../estado/navegador";
import { useNav, type Rutas } from "../navegacion";
import { useTema } from "../tema/apariencia";
import { SOMBRA } from "../tema/tokens";
import { Baldosa, F, Pulsable, SeccionH, Segmentado } from "../ui/base";
import { Icono, type NombreIcono } from "../ui/Icono";
import { SecreAnimada } from "../ui/Secre";
import { frescura } from "./chat/TarjetaNavegador";

/* ---------- hoja de actividad al tocar la cara (M-12, §4.7): Actividad, Navegador y Aprobaciones ---------- */

function FilaAct({
  icono,
  t1,
  t2,
  hora,
  derecha,
  onPress,
  tono,
}: {
  icono: NombreIcono;
  t1: string;
  t2?: string;
  hora?: string;
  derecha?: React.ReactNode;
  onPress?: () => void;
  tono?: "acc" | "hot";
}) {
  const t = useTema();
  const contenido = (
    <>
      <Baldosa n={icono} color={tono === "acc" ? t.acc : tono === "hot" ? t.hot : t.t1} />
      <View style={{ flex: 1 }}>
        <Text style={{ fontSize: 15, lineHeight: 20, fontWeight: "500", color: t.t1 }}>{t1}</Text>
        {t2 ? <Text style={[F.nota, { color: t.t2 }]}>{t2}</Text> : null}
        {hora ? <Text style={[F.hora, { color: t.t2, marginTop: 2 }]}>{hora}</Text> : null}
      </View>
      {derecha}
      {onPress ? <Icono n="chev" size={16} color={t.t2} /> : null}
    </>
  );
  const estilo = { flexDirection: "row" as const, gap: 12, alignItems: "center" as const, paddingVertical: 10, paddingHorizontal: 12, borderRadius: 16, minHeight: 56 };
  if (onPress)
    return (
      <Pulsable onPress={onPress} radio={16} label={[t1, t2].filter(Boolean).join(". ")} style={estilo}>
        {contenido}
      </Pulsable>
    );
  return <View style={estilo}>{contenido}</View>;
}

/** Estado honesto de una tarea: «Falló» solo si no hubo resultado (§2). */
const ESTADO_HONESTO: Record<EstadoTarea, string> = {
  en_cola: "En cola",
  trabajando: "Trabajando",
  esperandote: "Esperándote",
  hecha: "Hecha",
  parada: "Parada",
  no_aprobada: "No aprobada",
  fallida: "Falló",
};
const ICONO_ESTADO: Record<EstadoTarea, NombreIcono> = {
  en_cola: "clock",
  trabajando: "globe",
  esperandote: "hand",
  hecha: "ok",
  parada: "hand",
  no_aprobada: "slash",
  fallida: "alert",
};

type PasoVista = { n: number; frase: string; segundos: number; resultado: "ok" | "error" | null; agente: string };
type Detalle = { tarea: Tarea; cuando: string; pasos: PasoVista[] };

function lineaTarea(tarea: Tarea): string {
  const estado = ESTADO_HONESTO[tarea.estado];
  const motivo =
    tarea.estado === "esperandote"
      ? tarea.necesidad?.texto
      : tarea.estado === "en_cola"
        ? "Empieza cuando acabe la del campus"
        : tarea.estado === "trabajando"
          ? tarea.control === "tu"
            ? "Tienes el control"
            : tarea.paso_actual?.frase
          : tarea.motivo;
  return motivo ? `${estado} · ${motivo}` : estado;
}

/** La sesión abierta con «En directo» o «Hace 12 s»: la única fila de la hoja que lee el reloj. */
function FilaSesion({ tarea, onPress }: { tarea: Tarea; onPress: () => void }) {
  const n = useEstadoNavegador();
  const ahora = useAhora();
  const f = n.fotogramas[tarea.id];
  const fr = f ? frescura(f, ahora) : null;
  const que = n.conexion.estado === "sin_conexion" ? "Sin conexión" : !n.capacidades.navegador_en_vivo ? "Vista previa" : (fr?.texto ?? "Sin imagen todavía");
  return <FilaAct icono="globe" t1={tarea.sitio} t2={`${tarea.titulo} · ${que}`} onPress={onPress} />;
}

export function ActividadHoja() {
  const t = useTema();
  const nav = useNav();
  const ins = useSafeAreaInsets();
  const n = useEstadoNavegador();
  const cab = useCabeceraNavegador();
  const { fichas, aprobaciones: APROBACIONES } = useChat();
  const { recientes: TAREAS_RECIENTES, aprobacionesPasadas: APROBACIONES_PASADAS } = n;
  const [vista, setVista] = useState(0);
  const [detalleId, setDetalleId] = useState<string | null>(null);
  const { actividadDemo } = capacidadesUI(useModo().demo);

  const ahora: Detalle[] = n.activo
    ? [
        ...n.tareas.map((tarea) => ({
          tarea,
          cuando: "Ahora",
          pasos: (n.pasos[tarea.id] ?? []).map((p) => ({ ...p, frase: p.frase.replace(/…$/, "") })),
        })),
        ...n.anteriores.map((tarea) => ({ tarea, cuando: "Hoy", pasos: [] })),
      ]
    : [];
  const recientes: Detalle[] = TAREAS_RECIENTES.map((r) => ({ tarea: r.tarea, cuando: r.cuando, pasos: r.pasos }));
  const detalle = [...ahora, ...recientes].find((d) => d.tarea.id === detalleId) ?? null;
  const viva = n.activo ? n.tareaViva : null;

  const aprobHoy = (Object.keys(APROBACIONES) as IdAprobacion[])
    .filter((id) => fichas[id].st !== "pend")
    .map((id) => {
      const f = fichas[id];
      const a = APROBACIONES[id];
      const estado =
        f.st === "cuenta" ? "Enviando…" : f.st === "rechazada" ? "Rechazada" : f.st === "anulada" ? "Anulada al parar" : a.irreversible ? "Enviada" : "Aprobada";
      return { titulo: a.fila, estado, cuando: "Hoy" };
    });

  return (
    <View style={{ flex: 1, backgroundColor: t.sheet }}>
      <ScrollView contentContainerStyle={{ paddingHorizontal: 16, paddingBottom: ins.bottom + 40 }} showsVerticalScrollIndicator={false}>
        <Pressable accessibilityRole="button" accessibilityLabel="Cerrar" onPress={() => nav.goBack()} style={{ alignSelf: "center", width: 88, height: 44, alignItems: "center", justifyContent: "center" }}>
          <View style={{ width: 48, height: 4, borderRadius: 2, backgroundColor: t.t3 }} />
        </Pressable>
        <View style={{ alignItems: "center" }}>
          <SecreAnimada pose={cab?.pose ?? "reposo"} size={120} />
          {actividadDemo ? (
          <View style={{ position: "absolute", top: 88, left: "50%", marginLeft: 40 }}>
            <Pulsable
              label="Editar la cara de la secre"
              radio={22}
              style={[{ width: 44, height: 44, borderRadius: 22, backgroundColor: t.sheet, alignItems: "center", justifyContent: "center" }, SOMBRA.e1]}
            >
              <Icono n="pencil" size={20} color={t.t1} />
            </Pulsable>
          </View>
          ) : null}
          <Text style={[F.redonda, { fontSize: 22, lineHeight: 28, fontWeight: "500", color: t.t1, marginTop: 6 }]}>{NOMBRE_TITULO}</Text>
          <Text accessibilityLiveRegion="polite" style={[F.cuerpo, { color: cab?.acento ? t.acc : t.t2, marginTop: 2, textAlign: "center" }]}>
            {cab?.linea ?? (actividadDemo ? "Sin tareas en marcha · la próxima pasada, a las 19:00" : "Sin tareas en marcha")}
          </Text>
          {actividadDemo ? null : (
            <Text style={[F.apoyo, { color: t.t3, marginTop: 16, textAlign: "center", maxWidth: 290 }]}>
              Cuando {NOMBRE} trabaje en algo, lo verás aquí.
            </Text>
          )}
        </View>
        {!actividadDemo && n.tareas.length > 0 ? <>
          <SeccionH>Navegador</SeccionH>
          {[...n.tareas].reverse().map(tarea => (
            <FilaAct key={tarea.id} icono="globe" t1={tarea.sitio || tarea.titulo}
              t2={estadoWeb(tarea)} hora={new Date(tarea.actualizada).toLocaleTimeString("es-ES", {hour: "2-digit", minute: "2-digit"})}
              onPress={() => nav.navigate("Navegador", { tarea: tarea.id })} />
          ))}
        </> : null}
        {actividadDemo ? null : <HilosPendientes />}
        {actividadDemo ? (
        <>
        <Segmentado
          opciones={["Actividad", "Navegador", "Aprobaciones"]}
          sel={vista}
          onChange={(i) => {
            setVista(i);
            setDetalleId(null);
          }}
          pequeno
          style={{ marginTop: 18 }}
        />

        {vista === 0 && detalle ? <DetalleTarea d={detalle} onVolver={() => setDetalleId(null)} /> : null}
        {vista === 0 && !detalle ? (
          <>
            {ahora.length ? <SeccionH>Ahora</SeccionH> : null}
            {ahora.map((d) => (
              <FilaAct
                key={d.tarea.id}
                icono={ICONO_ESTADO[d.tarea.estado]}
                tono={d.tarea.estado === "esperandote" ? "acc" : d.tarea.estado === "fallida" ? "hot" : undefined}
                t1={d.tarea.titulo}
                t2={lineaTarea(d.tarea)}
                onPress={() => setDetalleId(d.tarea.id)}
              />
            ))}
            <SeccionH>Hoy y recientes</SeccionH>
            {recientes.map((d) => (
              <FilaAct
                key={d.tarea.id}
                icono={ICONO_ESTADO[d.tarea.estado]}
                tono={d.tarea.estado === "fallida" ? "hot" : undefined}
                t1={d.tarea.titulo}
                t2={lineaTarea(d.tarea)}
                hora={d.cuando}
                onPress={() => setDetalleId(d.tarea.id)}
              />
            ))}
          </>
        ) : null}

        {vista === 1 ? (
          <>
            <SeccionH>Sesión abierta</SeccionH>
            {viva ? (
              <FilaSesion
                tarea={viva}
                onPress={() => {
                  nav.goBack();
                  setTimeout(() => nav.navigate("Navegador", { tarea: viva.id }), 300);
                }}
              />
            ) : (
              <FilaAct icono="globe" t1="No hay ninguna sesión abierta" t2="Cuando la secre use tu ordenador, la verás aquí" />
            )}
            <SeccionH>Recientes</SeccionH>
            {TAREAS_RECIENTES.map((r) => (
              <FilaAct key={r.tarea.id} icono="globe" t1={r.tarea.sitio} t2={`${r.tarea.titulo} · ${ESTADO_HONESTO[r.tarea.estado]}`} hora={r.cuando} />
            ))}
          </>
        ) : null}

        {vista === 2 ? (
          <>
            {aprobHoy.length || n.recibos.length ? <SeccionH>Hoy</SeccionH> : null}
            {aprobHoy.map((a) => (
              <FilaAct key={a.titulo} icono={a.estado === "Rechazada" ? "slash" : a.estado === "Anulada al parar" ? "hand" : "ok"} t1={a.titulo} t2={a.estado} />
            ))}
            {n.recibos.map((r) => (
              <FilaAct key={r.en} icono="hand" t1={r.texto} t2="Enviada · la tocaste tú con el control · recibo guardado" />
            ))}
            <SeccionH>Antes</SeccionH>
            {APROBACIONES_PASADAS.map((a) => (
              <FilaAct
                key={a.titulo}
                icono={a.estado === "Enviada" ? "ok" : a.estado === "Caducada" ? "clock" : a.estado === "Deshecha" ? "retry" : "slash"}
                t1={a.titulo}
                t2={a.estado}
                hora={a.cuando}
              />
            ))}
          </>
        ) : null}
        </>
        ) : null}
      </ScrollView>
    </View>
  );
}

/** Detalle de una tarea: pasos numerados; los de un subagente, plegados bajo «Subagente 1». */
function DetalleTarea({ d, onVolver }: { d: Detalle; onVolver: () => void }) {
  const t = useTema();
  const grupos: { agente: string; pasos: PasoVista[] }[] = [];
  for (const p of d.pasos) {
    const ult = grupos[grupos.length - 1];
    if (ult && ult.agente === p.agente) ult.pasos.push(p);
    else grupos.push({ agente: p.agente, pasos: [p] });
  }
  return (
    <View>
      <Pressable accessibilityRole="button" onPress={onVolver} style={{ flexDirection: "row", alignItems: "center", gap: 4, minHeight: 44, marginHorizontal: 4 }}>
        <Icono n="back" size={18} color={t.acc} />
        <Text style={{ color: t.acc, fontSize: 15, lineHeight: 20, fontWeight: "600" }}>Actividad</Text>
      </Pressable>
      <Text accessibilityRole="header" style={[F.cuerpoM, { color: t.t1, marginHorizontal: 4 }]}>
        {d.tarea.titulo}
      </Text>
      <Text style={[F.nota, { color: t.t2, marginHorizontal: 4, marginTop: 2 }]}>
        {lineaTarea(d.tarea)} · {d.cuando}
      </Text>
      <SeccionH>Pasos</SeccionH>
      {d.pasos.length === 0 ? <Text style={[F.apoyo, { color: t.t2, marginHorizontal: 4 }]}>Todavía no ha empezado.</Text> : null}
      {grupos.map((g, i) =>
        g.agente === "principal" ? (
          g.pasos.map((p) => <FilaPaso key={`${i}-${p.n}`} p={p} />)
        ) : (
          <Subagente key={`${i}-${g.agente}`} nombre={g.agente.replace("subagente", "Subagente")} pasos={g.pasos} />
        ),
      )}
    </View>
  );
}

function FilaPaso({ p, sangria }: { p: PasoVista; sangria?: boolean }) {
  const t = useTema();
  const estado = p.resultado === "error" ? "Falló" : p.resultado === null ? "En marcha" : `${p.segundos} s`;
  return (
    <View
      accessible
      accessibilityLabel={`Paso ${p.n}: ${p.frase}. ${estado}`}
      style={{ flexDirection: "row", gap: 10, alignItems: "flex-start", paddingVertical: 6, paddingHorizontal: 4, marginLeft: sangria ? 24 : 0 }}
    >
      <View style={{ width: 24, height: 24, borderRadius: 12, backgroundColor: t.btn2, alignItems: "center", justifyContent: "center" }}>
        <Text style={[F.hora, { color: t.t1, fontWeight: "600" }]}>{p.n}</Text>
      </View>
      <Text style={[F.apoyo, { color: t.t1, flex: 1 }]}>{p.frase}</Text>
      <View style={{ flexDirection: "row", gap: 4, alignItems: "center" }}>
        {p.resultado === "error" ? <Icono n="alert" size={14} color={t.hot} /> : null}
        <Text style={[F.nota, { color: p.resultado === "error" ? t.hot : t.t2 }]}>{estado}</Text>
      </View>
    </View>
  );
}

function Subagente({ nombre, pasos }: { nombre: string; pasos: PasoVista[] }) {
  const t = useTema();
  const [abierto, setAbierto] = useState(false);
  return (
    <View>
      <Pressable
        accessibilityRole="button"
        accessibilityState={{ expanded: abierto }}
        onPress={() => setAbierto((v) => !v)}
        style={{ flexDirection: "row", gap: 6, alignItems: "center", minHeight: 44, paddingHorizontal: 4 }}
      >
        <View style={{ transform: [{ rotate: abierto ? "90deg" : "0deg" }] }}>
          <Icono n="chev" size={16} color={t.t2} />
        </View>
        <Text style={[F.apoyoM, { color: t.t2 }]}>
          {nombre} · {pasos.length} {pasos.length === 1 ? "paso" : "pasos"}
        </Text>
      </Pressable>
      {abierto ? pasos.map((p) => <FilaPaso key={p.n} p={p} sangria />) : null}
    </View>
  );
}

/* ---------- editor del correo: hoja a pantalla completa con teclado (I-02) ---------- */

export function EditorHoja({ params }: { params: Rutas["Editor"] }) {
  const t = useTema();
  const nav = useNav();
  const ins = useSafeAreaInsets();
  const { fichas, editar, aprobaciones } = useChat();
  const a = aprobaciones[params.id];
  const [texto, setTexto] = useState(fichas[params.id].texto);
  const [teclado, setTeclado] = useState(0);
  useEffect(() => {
    const s = Keyboard.addListener("keyboardWillShow", (e) => setTeclado(e.endCoordinates.height));
    const h = Keyboard.addListener("keyboardWillHide", () => setTeclado(0));
    return () => {
      s.remove();
      h.remove();
    };
  }, []);
  /* el teclado se cierra antes que la hoja */
  const salir = () => {
    Keyboard.dismiss();
    setTimeout(() => nav.goBack(), teclado ? 250 : 0);
  };
  const sep = { borderBottomWidth: StyleSheet.hairlineWidth * 2, borderBottomColor: t.sep };
  return (
    <View style={{ flex: 1, backgroundColor: t.sheet }}>
      <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", paddingTop: 8, paddingHorizontal: 6, paddingBottom: 4 }}>
        <Pressable accessibilityRole="button" onPress={salir} style={{ minHeight: 44, paddingHorizontal: 12, justifyContent: "center" }}>
          <Text style={{ fontSize: 17, color: t.acc }}>Cancelar</Text>
        </Pressable>
        <Text accessibilityRole="header" style={{ fontSize: 17, lineHeight: 22, fontWeight: "600", color: t.t1 }}>
          Editar el correo
        </Text>
        <Pressable
          accessibilityRole="button"
          onPress={() => {
            editar(params.id, texto);
            salir();
          }}
          style={{ minHeight: 44, paddingHorizontal: 12, justifyContent: "center" }}
        >
          <Text style={{ fontSize: 17, color: t.acc, fontWeight: "600" }}>Listo</Text>
        </Pressable>
      </View>
      <View style={{ marginHorizontal: 16, borderTopWidth: StyleSheet.hairlineWidth * 2, borderTopColor: t.sep }}>
        <View style={[{ flexDirection: "row", gap: 10, minHeight: 44, alignItems: "center" }, sep]}>
          <Text style={[F.apoyo, { color: t.t2, width: 56 }]}>Para</Text>
          <Text style={[F.apoyoM, { color: t.t1 }]}>{a.para}</Text>
        </View>
        <View style={[{ flexDirection: "row", gap: 10, minHeight: 44, alignItems: "center" }, sep]}>
          <Text style={[F.apoyo, { color: t.t2, width: 56 }]}>Asunto</Text>
          <Text style={[F.apoyoM, { color: t.t1 }]}>{a.asunto}</Text>
        </View>
      </View>
      <TextInput
        value={texto}
        onChangeText={setTexto}
        multiline
        autoFocus
        accessibilityLabel="Texto del correo"
        style={{ flex: 1, marginTop: 8, marginHorizontal: 16, fontSize: 17, lineHeight: 24, color: t.t1, textAlignVertical: "top" }}
      />
      <Text style={[F.nota, { color: t.t2, paddingTop: 6, paddingHorizontal: 16, paddingBottom: 10, marginBottom: teclado ? teclado - ins.bottom + 8 : ins.bottom }]}>
        Enviarlo sigue necesitando tu aprobación.
      </Text>
    </View>
  );
}
