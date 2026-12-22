import { Text, View } from "react-native";

import { useDemo } from "../estado/demo";
import { useAccionesPestana } from "../estado/pestana";
import { TemaLocal, useTema, useTemaPantalla } from "../tema/apariencia";
import { Boton, F, Ilus, Lista, Pulsable, SeccionH, Sep, Tarjeta, Titulo, Vacio } from "../ui/base";
import { Icono } from "../ui/Icono";
import type { Ilustracion } from "../ui/ilustraciones";
import { PaginaPestana } from "./comun";
import { dia } from "../datos/demo";

const TUYOS: [Ilustracion, string, string][] = [
  ["archivo", "Tracker de entregas", `Lo hice el ${dia(-2)} · se actualiza solo`],
  ["plan-estudio", "Plan de PROP", `Tres tardes hasta el ${dia(4)}`],
  ["apuntes", "Apuntes de APRNS", "Temas 1 a 4 · actualizado ayer"],
];

export function FilaIlus({ ilus, t1, t2, derecha, onPress, t2Color }: { ilus: Ilustracion; t1: string; t2: string; derecha?: React.ReactNode; onPress?: () => void; t2Color?: string }) {
  const t = useTema();
  const cuerpo = (
    <>
      <Ilus n={ilus} size={40} />
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text style={[F.fila, { color: t.t1 }]}>{t1}</Text>
        <Text style={[F.p14, { color: t2Color ?? t.t2 }]}>{t2}</Text>
      </View>
      {derecha}
    </>
  );
  const st = { flexDirection: "row" as const, gap: 12, alignItems: "center" as const, paddingVertical: 10, paddingLeft: 14, paddingRight: 12, minHeight: 64 };
  return onPress ? (
    <Pulsable onPress={onPress} style={st}>
      {cuerpo}
    </Pulsable>
  ) : (
    <View style={st}>{cuerpo}</View>
  );
}

/** Espacios va en gris en claro: sus espacios son tarjetas (`FONDO_PANTALLA`). */
export function EspaciosPantalla() {
  return (
    <TemaLocal tema={useTemaPantalla("espacios")}>
      <EspaciosContenido />
    </TemaLocal>
  );
}

function EspaciosContenido() {
  const t = useTema();
  const { vacios } = useDemo();
  const { setPestana } = useAccionesPestana();
  if (vacios.has("espacios"))
    return (
      <PaginaPestana>
        <Titulo>Espacios</Titulo>
        <Vacio ilus="archivo" titulo="Aún no tienes espacios" texto="Pídeme uno en el chat, por ejemplo «hazme un tracker de entregas».">
          <Boton pequeno onPress={() => setPestana("chat")}>
            Ir al chat
          </Boton>
        </Vacio>
      </PaginaPestana>
    );
  return (
    <PaginaPestana>
      <Titulo>Espacios</Titulo>
      <SeccionH>Tuyos</SeccionH>
      <Lista>
        {TUYOS.map(([il, a, b], i) => (
          <View key={a}>
            {i ? <Sep /> : null}
            <FilaIlus ilus={il} t1={a} t2={b} onPress={() => {}} derecha={<Icono n="chev" size={16} color={t.t2} />} />
          </View>
        ))}
      </Lista>
      <SeccionH>De la comunidad</SeccionH>
      <Tarjeta style={{ marginBottom: 12 }}>
        <View style={{ flexDirection: "row", gap: 12, alignItems: "center" }}>
          <Ilus n="examen" />
          <View style={{ flex: 1 }}>
            <Text style={[F.fila, { color: t.t1 }]}>Calendario de exámenes de tu facultad</Text>
            <View style={{ flexDirection: "row", gap: 5, alignItems: "center", marginTop: 1 }}>
              <Icono n="shield" size={16} color={t.t2} />
              <Text style={[F.nota, { color: t.t2 }]}>Verificado por la comunidad</Text>
            </View>
          </View>
        </View>
        <View style={{ marginTop: 12, flexDirection: "row", gap: 9, alignItems: "center" }}>
          <Icono n="eye" size={16} color={t.t2} />
          <Text style={[F.p14, { color: t.t2 }]}>Solo lee el calendario público de la facultad</Text>
        </View>
        <View style={{ flexDirection: "row", marginTop: 12 }}>
          <Boton>Abrir</Boton>
        </View>
      </Tarjeta>
      <View style={{ flexDirection: "row", marginTop: 4 }}>
        <Boton icono="plus">Publicar un espacio</Boton>
      </View>
    </PaginaPestana>
  );
}
