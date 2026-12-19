import { useEffect } from "react";
import { Pressable, ScrollView, Text, useWindowDimensions, View } from "react-native";
import Svg, { Circle } from "react-native-svg";

import type { Necesidad, Tarea } from "../../datos/navegador";
import { idAprobacion, segundosRestantes, useAhoraDeshacer, useAprobaciones, VENTANA_DESHACER_MS } from "../../estado/chat";
import { useNav } from "../../navegacion";
import { useTema } from "../../tema/apariencia";
import { R, SOMBRA } from "../../tema/tokens";
import { Baldosa, Boton, Cristal, F, toque, Pulsable } from "../../ui/base";
import { Icono } from "../../ui/Icono";
import { EnlaceTarea, ETIQUETA_NECESIDAD, PiezaNecesidad } from "./Necesidades";

/** Una pieza del mazo: una aprobación de siempre (quizá de una tarea) o algo que Naru necesita. */
export type PiezaMazo = { k: "aprobacion"; id: string; tarea?: Tarea; caduca?: number } | { k: "necesidad"; n: Necesidad };

/**
 * Mazo sobre el compositor (I-01, I-02, I-06, I-07). Sin `piezas` son las aprobaciones pendientes
 * del chat (de la demo o del backend, `useAprobaciones`); con `piezas`, lo que pida la demo del navegador, varias a la vez («Código 1 de 2», §4.4).
 * Compacto: como mucho el 38 % de la pantalla y la cita a 2 líneas; el texto entero, en «Ver y editar».
 */
export function Mazo({
  abajo,
  altoMax,
  onAlto,
  piezas,
  indice: indiceProp,
  setIndice: setIndiceProp,
}: {
  abajo: number;
  altoMax: number;
  onAlto: (h: number) => void;
  piezas?: PiezaMazo[];
  indice?: number;
  setIndice?: (i: number) => void;
}) {
  const t = useTema();
  const nav = useNav();
  const { height: H } = useWindowDimensions();
  const chat = useAprobaciones();
  const { fichas, decidir, aprobaciones: APROBACIONES } = chat;
  const lista: PiezaMazo[] = piezas ?? chat.pendientes.map((id) => ({ k: "aprobacion" as const, id }));
  const indice = Math.max(0, Math.min(indiceProp ?? chat.indice, lista.length - 1));
  const setIndice = setIndiceProp ?? chat.setIndice;
  const pieza = lista[indice];
  useEffect(() => {
    if (!pieza) onAlto(0);
  }, [pieza, onAlto]);
  if (!pieza) return null;
  const id = pieza.k === "aprobacion" ? pieza.id : undefined;
  /* «Ver y editar» abre el editor de la demo; las reales no traen texto editable (sin `cita`) */
  const idEditor = idAprobacion(id);
  const a = id ? APROBACIONES[id] : undefined;
  const f = id ? fichas[id] : undefined;
  const muchas = lista.length > 1;
  const soloAprobaciones = lista.every((p) => p.k === "aprobacion");
  const etiqueta = pieza.k === "aprobacion" ? "Aprobación" : ETIQUETA_NECESIDAD[pieza.n.tipo];
  const tope = Math.min(altoMax, Math.round(H * 0.38));

  return (
    <View onLayout={(e) => onAlto(e.nativeEvent.layout.height)} style={{ position: "absolute", left: 12, right: 12, bottom: abajo, zIndex: 24 }}>
      {muchas ? (
        <View
          style={[
            { position: "absolute", left: 18, right: 18, top: -6, height: 26, borderTopLeftRadius: 16, borderTopRightRadius: 16, backgroundColor: t.card, opacity: 0.55 },
            SOMBRA.e1,
          ]}
        />
      ) : null}
      <View style={[{ borderRadius: 20, backgroundColor: t.card, maxHeight: tope, borderCurve: "continuous" }, SOMBRA.e3]}>
        <ScrollView
          bounces={false}
          showsVerticalScrollIndicator={false}
          keyboardShouldPersistTaps="handled"
          contentContainerStyle={{ paddingTop: 4, paddingHorizontal: 14, paddingBottom: 12 }}
          accessibilityLabel={a ? `Aprobación: ${a.titulo}` : pieza.k === "necesidad" ? `${etiqueta}: ${pieza.n.texto}` : etiqueta}
        >
          <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", minHeight: 32, marginRight: -10 }}>
            <Text accessibilityLiveRegion="polite" style={[F.nota, { color: t.t2 }]}>
              {muchas ? `${etiqueta} ${indice + 1} de ${lista.length}` : etiqueta}
            </Text>
            {muchas ? (
              <View style={{ flexDirection: "row" }}>
                <FlechaMazo n="back" label={soloAprobaciones ? "Aprobación anterior" : "Anterior"} off={indice === 0} onPress={() => setIndice(indice - 1)} />
                <FlechaMazo n="chev" label={soloAprobaciones ? "Aprobación siguiente" : "Siguiente"} off={indice >= lista.length - 1} onPress={() => setIndice(indice + 1)} />
              </View>
            ) : null}
          </View>
          {pieza.k === "necesidad" ? <PiezaNecesidad key={pieza.n.id} n={pieza.n} enMazo /> : null}
          {id && a && f ? (
            <>
              <View style={{ flexDirection: "row", gap: 10, alignItems: "flex-start" }}>
                <Baldosa n={a.icono} size={32} />
                <View style={{ flex: 1 }}>
                  <Text style={[F.apoyoM, { color: t.t1, fontWeight: "600" }]}>{a.titulo}</Text>
                  <Text numberOfLines={2} style={[F.nota, { color: t.t2 }]}>
                    {a.sub}
                  </Text>
                </View>
              </View>
              {pieza.k === "aprobacion" && pieza.tarea ? <EnlaceTarea titulo={pieza.tarea.titulo} sitio={pieza.tarea.sitio} caduca={pieza.caduca ?? 0} /> : null}
              {a.caduca ? (
                <View style={{ flexDirection: "row", gap: 6, alignItems: "center", marginTop: 6 }}>
                  <Icono n="clock" size={16} color={t.t2} />
                  <Text numberOfLines={1} style={[F.nota, { color: t.t2, flex: 1 }]}>
                    {a.caduca}
                  </Text>
                </View>
              ) : null}
              {a.cita && idEditor ? (
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel="Ver y editar el texto"
                  onPress={() => nav.navigate("Editor", { id: idEditor })}
                  style={{ marginTop: 8, paddingVertical: 8, paddingHorizontal: 12, borderRadius: 14, backgroundColor: t.quote }}
                >
                  <Text numberOfLines={2} style={[F.nota, { color: t.t1 }]}>
                    {f.texto}
                  </Text>
                  <View style={{ flexDirection: "row", alignItems: "center", gap: 4, marginTop: 4 }}>
                    <Icono n="pencil" size={14} color={t.acc} />
                    <Text style={{ color: t.acc, fontSize: 13, lineHeight: 18, fontWeight: "600" }}>{f.editada ? "Editado por ti · Ver y editar" : "Ver y editar"}</Text>
                  </View>
                </Pressable>
              ) : null}
              <View style={{ flexDirection: "row", gap: 8, marginTop: 10 }}>
                <Boton compacto onPress={() => decidir(id, false)}>
                  {a.no}
                </Boton>
                <Boton compacto tipo="pri" onPress={() => decidir(id, true)}>
                  {a.si}
                </Boton>
              </View>
            </>
          ) : null}
        </ScrollView>
      </View>
    </View>
  );
}

function FlechaMazo({ n, label, off, onPress }: { n: "back" | "chev"; label: string; off: boolean; onPress: () => void }) {
  const t = useTema();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ disabled: off }}
      disabled={off}
      onPress={() => {
        toque();
        onPress();
      }}
      style={{ width: 44, height: 44, alignItems: "center", justifyContent: "center", opacity: off ? 0.3 : 1 }}
    >
      <Icono n={n} size={20} color={t.t1} />
    </Pressable>
  );
}

/* ---------- barras de Deshacer: una por aprobación, con su anillo; dos visibles y «+N más» ---------- */

const CIRC = 2 * Math.PI * 16;

export function BarrasDeshacer({ abajo, onAlto }: { abajo: number; onAlto: (h: number) => void }) {
  const t = useTema();
  const { barras, fichas, deshacer, aprobaciones: APROBACIONES } = useAprobaciones();
  const ahora = useAhoraDeshacer();
  useEffect(() => {
    if (!barras.length) onAlto(0);
  }, [barras.length, onAlto]);
  if (!barras.length) return null;
  // Las dos que vencen antes son las visibles; el resto se cuenta.
  const visibles = barras.slice(-2).reverse();
  const extra = barras.length - visibles.length;
  return (
    <View
      accessibilityLiveRegion="polite"
      onLayout={(e) => onAlto(e.nativeEvent.layout.height)}
      pointerEvents="box-none"
      style={{ position: "absolute", left: 16, right: 16, bottom: abajo, zIndex: 26, gap: 8 }}
    >
      {extra > 0 ? (
        <View style={{ alignSelf: "center" }}>
          <Cristal radio={999}>
            <Text style={[F.nota, { color: t.t2, paddingVertical: 4, paddingHorizontal: 12 }]}>+{extra} más</Text>
          </Cristal>
        </View>
      ) : null}
      {visibles.map((id) => {
        const a = APROBACIONES[id];
        if (!a) return null;
        const hasta = fichas[id]?.hasta ?? 0;
        const resto = Math.max(0, hasta - ahora);
        const s = segundosRestantes(hasta, ahora);
        return (
          <Cristal key={id} radio={28}>
            <View style={{ minHeight: 56, flexDirection: "row", alignItems: "center", gap: 12, paddingVertical: 6, paddingRight: 6, paddingLeft: 9 }}>
              <View style={{ width: 38, height: 38 }}>
                <Svg width={38} height={38} style={{ transform: [{ rotate: "-90deg" }] }}>
                  <Circle cx={19} cy={19} r={16} stroke={t.btn2} strokeWidth={3} fill="none" />
                  <Circle
                    cx={19}
                    cy={19}
                    r={16}
                    stroke={t.acc}
                    strokeWidth={3}
                    fill="none"
                    strokeLinecap="round"
                    strokeDasharray={CIRC}
                    strokeDashoffset={CIRC * (1 - resto / VENTANA_DESHACER_MS)}
                  />
                </Svg>
                <View style={{ position: "absolute", top: 0, left: 0, right: 0, bottom: 0, alignItems: "center", justifyContent: "center" }}>
                  <Text style={{ fontSize: 15, fontWeight: "600", color: t.t1, fontVariant: ["tabular-nums"] }}>{s}</Text>
                </View>
              </View>
              <View style={{ flex: 1, minWidth: 0 }}>
                <Text style={[F.apoyoM, { color: t.t1 }]}>{a.u1}</Text>
                <Text style={[F.nota, { color: t.t2 }]}>{a.u2}</Text>
              </View>
              <Pulsable
                label={`Deshacer: ${a.u1} ${a.u2}`}
                haptica="no"
                radio={22}
                onPress={() => {
                  toque();
                  deshacer(id);
                }}
                style={{ minHeight: 44, paddingHorizontal: 18, borderRadius: 22, backgroundColor: t.btn1, justifyContent: "center" }}
              >
                <Text style={{ color: t.btn1T, fontWeight: "600", fontSize: 15, lineHeight: 20 }}>Deshacer</Text>
              </Pulsable>
            </View>
          </Cristal>
        );
      })}
    </View>
  );
}
