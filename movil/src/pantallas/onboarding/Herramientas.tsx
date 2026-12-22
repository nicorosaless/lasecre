import { View } from "react-native";

import { marcaDe } from "../../estado/conexiones";
import { filaHerramienta, pieHerramientas, type Herramienta, type Onboarding } from "../../estado/onboarding";
import { useTema } from "../../tema/apariencia";
import { Boton, Enlace, Lista, Sep, Tx } from "../../ui/base";
import { Icono } from "../../ui/Icono";
import { MarcaVista } from "../../ui/Logo";
import { Linea, Pagina, useLetraGrande } from "./piezas";

function Fila({ h, ocupada, bloqueada, fallo, alConectar, alAMano }: { h: Herramienta; ocupada: boolean; bloqueada: boolean; fallo: string | null; alConectar: () => void; alAMano: () => void }) {
  const t = useTema();
  const grande = useLetraGrande();
  const f = filaHerramienta(h, ocupada, fallo);
  const accion =
    f.boton === "hecho" ? (
      <View accessible accessibilityLabel={`${h.nombre}, conectado`} style={{ width: 28, height: 28, borderRadius: 14, backgroundColor: t.btn1, alignItems: "center", justifyContent: "center" }}>
        <Icono n="ok" size={16} trazo={2.4} color={t.btn1T} />
      </View>
    ) : (
      <Boton pequeno tipo={f.boton === "conectar" ? "pri" : "sec"} disabled={bloqueada} onPress={alConectar} label={f.boton === "conectar" ? `Conectar ${h.nombre}` : `Conectando ${h.nombre}`} style={{ alignSelf: grande ? "flex-start" : "center" }}>
        {f.boton === "conectar" ? "Conectar" : "Conectando…"}
      </Boton>
    );
  return (
    <View style={{ flexDirection: "row", gap: 12, paddingHorizontal: 16, paddingVertical: 14 }}>
      <MarcaVista marca={marcaDe(h.id, h.nombre)} />
      <View style={{ flex: 1, flexDirection: grande ? "column" : "row", gap: grande ? 10 : 12, alignItems: grande ? "flex-start" : "center" }}>
        <View style={grande ? undefined : { flex: 1 }}>
          <Tx v="fila">{h.nombre}</Tx>
          <Tx v="p14" c={f.tono === "error" ? "hot" : "t2"}>
            {f.sub}
          </Tx>
          {f.aMano ? (
            <Enlace onPress={alAMano} style={{ alignSelf: "flex-start", paddingHorizontal: 0 }}>
              Pegar la clave a mano
            </Enlace>
          ) : null}
        </View>
        {accion}
      </View>
    </View>
  );
}

/** Las cuentas que lee: las que da el servidor, cada una con su «Conectar». Sin «Saltar». */
export function Herramientas({
  o,
  ocupada,
  fallos,
  aviso,
  acabando,
  alConectar,
  alAMano,
  alEmpezar,
  alReintentar,
  alVolver,
  alCerrar,
}: {
  o: Onboarding;
  ocupada: string | null;
  fallos: Record<string, string>;
  aviso: React.ReactNode;
  acabando: boolean;
  alConectar: (id: string) => void;
  alAMano: (h: Herramienta) => void;
  alEmpezar: () => void;
  alReintentar: () => void;
  alVolver: () => void;
  alCerrar?: () => void;
}) {
  return (
    <Pagina
      gesto={ocupada ? "buscando" : o.puedeSeguir ? "hecho" : "escuchando"}
      titulo="Tus herramientas"
      texto="Leo lo que conectes para avisarte a tiempo. No envío ni borro nada sin tu OK."
      alVolver={alVolver}
      alCerrar={alCerrar}
      pie={
        <>
          {fallos.fin ? (
            <Linea tipo="error">{fallos.fin}</Linea>
          ) : (
            <Tx v="p14" c="t2" accessibilityLiveRegion="polite" style={{ textAlign: "center" }}>
              {acabando ? "Preparo el chat…" : pieHerramientas(o)}
            </Tx>
          )}
          <View style={{ flexDirection: "row" }}>
            <Boton tipo="pri" disabled={!o.puedeSeguir || acabando || ocupada !== null} onPress={alEmpezar}>
              {acabando ? "Empezando…" : "Empezar"}
            </Boton>
          </View>
        </>
      }
    >
      {aviso}
      {o.herramientas.length ? (
        <Lista>
          {o.herramientas.map((h, i) => (
            <View key={h.id}>
              {i ? <Sep /> : null}
              <Fila h={h} ocupada={ocupada === h.id} bloqueada={ocupada !== null} fallo={fallos[h.id] ?? null} alConectar={() => alConectar(h.id)} alAMano={() => alAMano(h)} />
            </View>
          ))}
        </Lista>
      ) : (
        <View style={{ alignItems: "center", gap: 14 }}>
          <Tx c="t2" style={{ textAlign: "center", maxWidth: 330 }}>
            Tu servidor no tiene ninguna herramienta que conectar. Actualízalo y vuelve a mirar.
          </Tx>
          <Boton pequeno icono="retry" onPress={alReintentar} style={{ alignSelf: "center" }}>
            Volver a mirar
          </Boton>
        </View>
      )}
    </Pagina>
  );
}
