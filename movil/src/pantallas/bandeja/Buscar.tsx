/**
 * Buscar en la Bandeja y en Plazos: resultados mientras escribes, sin red y con la coincidencia
 * marcada. Desde el teclado se convierte en pregunta a la secre, con la respuesta según llega.
 */
import AsyncStorage from "@react-native-async-storage/async-storage";
import * as Haptics from "expo-haptics";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ActivityIndicator, Keyboard, KeyboardAvoidingView, Modal, Pressable, ScrollView, Text, TextInput, View } from "react-native";
import Animated, { FadeIn } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import type { PlazoApi } from "../../api/tipos";
import { textoVence, type Elemento } from "../../estado/bandejaVista";
import {
  buscar,
  CLAVE_RECIENTES,
  esPregunta,
  leerRecientes,
  nuevaRespuesta,
  recordarBusqueda,
  reducirRespuesta,
  sugerencias,
  type EventoRespuesta,
  type Respuesta,
  type Resultado,
} from "../../estado/busqueda";
import { TemaLocal, useTema } from "../../tema/apariencia";
import { extraBandeja, R } from "../../tema/tokens";
import { Ilus } from "../../ui/base";
import { Icono } from "../../ui/Icono";
import { Markdown } from "../../ui/Markdown";
import { analizar } from "../../ui/markdown";
import { SecreFija } from "../../ui/Secre";
import { CabeceraSeccion, FilaAviso, LADO, Marcado } from "./piezas";

/** Lanza la pregunta; devuelve cómo pararla. */
export type Preguntar = (q: string, alEvento: (e: EventoRespuesta) => void) => () => void;

/** Un aviso, con la misma fila que en la lista; un plazo, con su fecha entera. */
function FilaResultado({ r, q, ahora, onPress }: { r: Resultado; q: string; ahora: Date; onPress: () => void }) {
  const t = useTema();
  if (r.elemento) return <FilaAviso e={r.elemento} q={q} fondo={t.bg} ahora={ahora} alAbrir={onPress} alCerrar={onPress} sinDeslizar />;
  return (
    <Pressable accessibilityRole="button" onPress={onPress} style={({ pressed }) => ({ flexDirection: "row", gap: 12, paddingVertical: 11, paddingHorizontal: 20, backgroundColor: pressed ? t.sep : "transparent" })}>
      <Ilus n="entrega" size={LADO} />
      <View style={{ flex: 1, minWidth: 0 }}>
        <Marcado texto={r.meta || "Plazo"} q={q} style={{ fontSize: 14, lineHeight: 19, fontWeight: "600", color: t.t1 }} />
        <Marcado texto={r.titulo} q={q} lineas={2} style={{ fontSize: 15, lineHeight: 20, color: t.t1, marginTop: 1 }} />
        {r.cuando ? <Text style={{ fontSize: 14, lineHeight: 19, color: t.t2, marginTop: 2 }}>{textoVence(r.cuando, ahora)}</Text> : null}
      </View>
    </Pressable>
  );
}

function TarjetaRespuesta({ r, alParar }: { r: Respuesta; alParar: () => void }) {
  const t = useTema();
  const bloques = useMemo(() => analizar(r.texto), [r.texto]);
  const vivo = r.estado === "pensando" || r.estado === "escribiendo";
  return (
    <View style={{ marginHorizontal: 20, padding: 16, borderRadius: R.tarjeta, borderCurve: "continuous", backgroundColor: t.card }}>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 8, marginBottom: 8 }}>
        <SecreFija pose={vivo ? "trabajando" : "reposo"} size={24} />
        <Text style={{ flex: 1, fontSize: 13, lineHeight: 18, fontWeight: "600", color: t.t2 }}>{vivo && !r.texto ? "La secre está mirando…" : "La secre"}</Text>
        {vivo ? (
          <Pressable accessibilityRole="button" accessibilityLabel="Parar la respuesta" onPress={alParar} style={{ height: 28, paddingLeft: 7, paddingRight: 10, borderRadius: 14, backgroundColor: t.btn2, flexDirection: "row", alignItems: "center", gap: 4 }}>
            <Icono n="stop" size={14} color={t.t1} />
            <Text style={{ fontSize: 13, fontWeight: "600", color: t.t1 }}>Parar</Text>
          </Pressable>
        ) : null}
      </View>
      {r.texto ? (
        <Animated.View entering={FadeIn.duration(220)} accessibilityLiveRegion="polite">
          <Markdown bloques={bloques} color={t.t1} />
        </Animated.View>
      ) : (
        <ActivityIndicator color={t.t2} style={{ alignSelf: "flex-start", marginVertical: 4 }} />
      )}
      {r.estado === "parada" ? <Text style={{ fontSize: 13, color: t.t2, marginTop: 6 }}>Parada.</Text> : null}
      {r.estado === "error" ? <Text style={{ fontSize: 14, color: t.hot, marginTop: 6 }}>{r.error}</Text> : null}
    </View>
  );
}

export function Busqueda({
  visible,
  alCerrar,
  elementos,
  plazos,
  ahora,
  abrir,
  abrirPlazo,
  preguntar,
  hoja,
}: {
  visible: boolean;
  alCerrar: () => void;
  elementos: readonly Elemento[];
  plazos: readonly PlazoApi[];
  ahora: Date;
  abrir: (e: Elemento) => void;
  abrirPlazo: () => void;
  preguntar: Preguntar;
  /** la hoja del aviso abierto desde la búsqueda: va dentro de su modal para subir encima */
  hoja?: ReactNode;
}) {
  const t = useTema();
  const x = extraBandeja(t);
  const ins = useSafeAreaInsets();
  const [q, setQ] = useState("");
  const [recientes, setRecientes] = useState<string[]>([]);
  const [resp, setResp] = useState<Respuesta | null>(null);
  const parar = useRef<(() => void) | null>(null);
  const campo = useRef<React.ComponentRef<typeof TextInput>>(null);
  useEffect(() => {
    AsyncStorage.getItem(CLAVE_RECIENTES)
      .then((v) => setRecientes(leerRecientes(v)))
      .catch(() => {});
  }, []);
  useEffect(() => {
    if (!visible) {
      parar.current?.();
      parar.current = null;
      setResp(null);
      setQ("");
    }
  }, [visible]);
  const recordar = (texto: string) => {
    const n = recordarBusqueda(recientes, texto);
    setRecientes(n);
    AsyncStorage.setItem(CLAVE_RECIENTES, JSON.stringify(n)).catch(() => {});
  };
  const grupos = useMemo(() => buscar(elementos, plazos, q), [elementos, plazos, q]);
  const sug = useMemo(() => sugerencias(elementos), [elementos]);
  const porId = useMemo(() => {
    const m = new Map<string, Resultado>();
    for (const e of elementos) m.set(e.id, { id: e.id, tipo: "aviso", titulo: e.asunto, meta: e.quien, cuando: e.cuando, origen: e.origen, elemento: e });
    for (const p of plazos) m.set(p.id, { id: p.id, tipo: "plazo", titulo: p.titulo, meta: [p.fuente_nombre, p.asignatura_corta || p.asignatura, p.nota].filter(Boolean).join(" · "), cuando: p.fecha ? new Date(p.fecha) : null, origen: p.origen, plazo: p });
    return m;
  }, [elementos, plazos]);

  const lanzar = (pregunta: string) => {
    const pq = pregunta.trim();
    if (!pq) return;
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => {});
    parar.current?.();
    setQ(pq);
    recordar(pq);
    Keyboard.dismiss();
    setResp(nuevaRespuesta(pq));
    parar.current = preguntar(pq, (ev) => setResp((r) => (r ? reducirRespuesta(r, ev) : r)));
  };
  const pararYa = () => {
    parar.current?.();
    parar.current = null;
    setResp((r) => (r ? reducirRespuesta(r, { tipo: "parar" }) : r));
  };
  const tocar = (r: Resultado) => {
    if (q.trim()) recordar(q);
    // el aviso sube encima de la búsqueda, sin esperar a que se cierre (`hoja`); al cerrarlo vuelves a los resultados
    if (r.elemento) abrir(r.elemento);
    else {
      alCerrar();
      abrirPlazo();
    }
  };

  const fuentes = resp ? resp.fuentes.map((id) => porId.get(id)).filter((r): r is Resultado => !!r) : [];
  const fila = (texto: string, icono: ReactNode, onPress: () => void, derecha?: ReactNode) => (
    <Pressable key={texto} accessibilityRole="button" onPress={onPress} style={({ pressed }) => ({ minHeight: 48, flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 20, backgroundColor: pressed ? t.sep : "transparent" })}>
      <View style={{ width: 24, alignItems: "center" }}>{icono}</View>
      <Text numberOfLines={1} style={{ flex: 1, fontSize: 16, lineHeight: 21, color: t.t1 }}>
        {texto}
      </Text>
      {derecha}
    </Pressable>
  );

  return (
    <Modal visible={visible} animationType="fade" presentationStyle="overFullScreen" transparent onRequestClose={alCerrar}>
      <TemaLocal tema={t}>
        <KeyboardAvoidingView behavior="padding" style={{ flex: 1, backgroundColor: t.bg, paddingTop: ins.top + 4 }}>
          <View style={{ flexDirection: "row", alignItems: "flex-start", gap: 12, paddingHorizontal: 16, paddingBottom: 10 }}>
            <View style={{ flex: 1, minHeight: 44, borderRadius: 22, backgroundColor: t.chip, borderWidth: 1.5, borderColor: extraBandeja(t).aroBusqueda, flexDirection: "row", alignItems: resp ? "flex-start" : "center", gap: 8, paddingLeft: 10, paddingRight: 8, paddingVertical: resp ? 10 : 0 }}>
              <SecreFija pose="reposo" size={24} />
              <TextInput
                ref={campo}
                autoFocus
                value={q}
                onChangeText={(v) => {
                  setQ(v);
                  if (resp) {
                    parar.current?.();
                    setResp(null);
                  }
                }}
                onFocus={() => {
                  if (resp && resp.estado !== "pensando" && resp.estado !== "escribiendo") setResp(null);
                }}
                placeholder="Busca o pregunta"
                placeholderTextColor={t.t2}
                returnKeyType="search"
                multiline={!!resp}
                submitBehavior="blurAndSubmit"
                onSubmitEditing={() => {
                  if (esPregunta(q)) lanzar(q);
                  else {
                    if (q.trim()) recordar(q);
                    Keyboard.dismiss();
                  }
                }}
                accessibilityLabel="Busca o pregúntale a la secre"
                style={{ flex: 1, fontSize: 17, lineHeight: 22, color: t.t1, paddingVertical: 0 }}
              />
              {q ? (
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel="Borrar"
                  hitSlop={10}
                  onPress={() => {
                    pararYa();
                    setResp(null);
                    setQ("");
                    campo.current?.focus();
                  }}
                >
                  <View style={{ width: 19, height: 19, borderRadius: 10, backgroundColor: t.t3, alignItems: "center", justifyContent: "center", marginTop: resp ? 2 : 0 }}>
                    <Icono n="close" size={12} trazo={2.4} color={t.bg} />
                  </View>
                </Pressable>
              ) : null}
            </View>
            <Pressable accessibilityRole="button" onPress={alCerrar} style={{ height: 44, justifyContent: "center" }}>
              <Text style={{ fontSize: 17, fontWeight: "600", color: t.t1 }}>Cancelar</Text>
            </Pressable>
          </View>

          <ScrollView keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag" contentContainerStyle={{ paddingBottom: 24 }}>
            {resp ? (
              <Animated.View entering={FadeIn.duration(220)}>
                <TarjetaRespuesta r={resp} alParar={pararYa} />
                {fuentes.length ? (
                  <>
                    <CabeceraSeccion titulo="Lo que he mirado" arriba={20} />
                    <View>
                      {fuentes.map((r) => (
                        <FilaResultado key={r.id} r={r} q="" ahora={ahora} onPress={() => tocar(r)} />
                      ))}
                    </View>
                  </>
                ) : null}
              </Animated.View>
            ) : q.trim() ? (
              grupos.length ? (
                grupos.map((g, gi) => (
                  <View key={g.titulo}>
                    <CabeceraSeccion titulo={g.titulo} arriba={gi === 0 ? 8 : 24} />
                    <View>
                      {g.resultados.map((r) => (
                        <FilaResultado key={r.id} r={r} q={q} ahora={ahora} onPress={() => tocar(r)} />
                      ))}
                    </View>
                  </View>
                ))
              ) : (
                <Text style={{ fontSize: 15, lineHeight: 20, color: t.t2, paddingHorizontal: 20, paddingTop: 12 }}>
                  No encuentro nada con «{q.trim()}» aquí. Pregúntaselo a la secre: mira también en lo archivado.
                </Text>
              )
            ) : (
              <>
                {recientes.length ? (
                  <>
                    <CabeceraSeccion
                      titulo="Recientes"
                      arriba={12}
                      accion={{
                        texto: "Borrar",
                        hacer: () => {
                          setRecientes([]);
                          AsyncStorage.removeItem(CLAVE_RECIENTES).catch(() => {});
                        },
                      }}
                    />
                    <View>
                      {recientes.map((r) =>
                        fila(
                          r,
                          <Icono n="clock" size={18} color={t.t2} />,
                          () => (esPregunta(r) ? lanzar(r) : setQ(r)),
                          <Pressable accessibilityRole="button" accessibilityLabel={`Poner «${r}» en el campo`} hitSlop={8} onPress={() => setQ(r)}>
                            <View style={{ transform: [{ rotate: "-135deg" }] }}>
                              <Icono n="up" size={18} color={t.t3} />
                            </View>
                          </Pressable>,
                        ),
                      )}
                    </View>
                  </>
                ) : null}
                <CabeceraSeccion titulo="Pregúntale" />
                <View>{sug.map((s) => fila(s, <SecreFija pose="reposo" size={22} />, () => lanzar(s)))}</View>
              </>
            )}
          </ScrollView>

          {q.trim() && !resp ? (
            <Animated.View entering={FadeIn.duration(180)} style={{ paddingHorizontal: 16, paddingVertical: 8 }}>
              <Pressable
                accessibilityRole="button"
                accessibilityHint="Le pregunta a la secre lo que has escrito"
                onPress={() => lanzar(q)}
                style={({ pressed }) => [
                  { height: 42, borderRadius: 21, backgroundColor: t.card, borderWidth: 1, borderColor: x.borde, flexDirection: "row", alignItems: "center", gap: 8, paddingLeft: 9, paddingRight: 14, opacity: pressed ? 0.8 : 1 },
                  { shadowColor: "#000", shadowOpacity: t.modo === "claro" ? 0.12 : 0.5, shadowRadius: 18, shadowOffset: { width: 0, height: 6 } },
                ]}
              >
                <SecreFija pose="reposo" size={22} />
                <Text numberOfLines={1} style={{ flex: 1, fontSize: 15, fontWeight: "600", color: t.t1 }}>
                  Preguntar a la secre
                </Text>
                <Icono n="chev" size={16} color={t.t3} />
              </Pressable>
            </Animated.View>
          ) : null}
        </KeyboardAvoidingView>
        {hoja}
      </TemaLocal>
    </Modal>
  );
}

