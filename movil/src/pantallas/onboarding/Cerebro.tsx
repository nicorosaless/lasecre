import { ActivityIndicator, View } from "react-native";

import { filaOpcion, marcaOpcion, type Onboarding, type Opcion } from "../../estado/onboarding";
import { useTema } from "../../tema/apariencia";
import { Boton, Lista, Pulsable, Sep, Tx } from "../../ui/base";
import { Icono } from "../../ui/Icono";
import { MarcaVista } from "../../ui/Logo";
import { Linea, Pagina } from "./piezas";

/** Con qué modelo piensa la secre: los logos que da el servidor. Al encenderse, se pasa solo a Herramientas. */
export function Cerebro({
  o,
  ocupada,
  fallos,
  aviso,
  alElegir,
  alSeguir,
  alCerrar,
}: {
  o: Onboarding;
  ocupada: string | null;
  fallos: Record<string, string>;
  /** sin conexión, encima de la lista */
  aviso: React.ReactNode;
  alElegir: (op: Opcion) => void;
  /** solo al volver a mirarlo con uno ya puesto */
  alSeguir?: () => void;
  alCerrar?: () => void;
}) {
  const t = useTema();
  const { opciones } = o.cerebro;
  const fallo = opciones.map((op) => fallos[op.id]).find(Boolean);
  return (
    <Pagina
      gesto={ocupada ? "buscando" : "pensando"}
      titulo={o.nombre ? `Hola, ${o.nombre}. ¿Con qué pienso?` : "¿Con qué pienso?"}
      texto="Usa una cuenta tuya. La clave se queda en tu servidor."
      alCerrar={alCerrar}
      pie={
        alSeguir ? (
          <View style={{ flexDirection: "row" }}>
            <Boton tipo="pri" onPress={alSeguir}>
              Seguir
            </Boton>
          </View>
        ) : undefined
      }
    >
      {aviso}
      {opciones.length ? (
        <Lista>
          {opciones.map((op, i) => {
            const f = filaOpcion(op, o.cerebro, ocupada === op.id);
            return (
              <View key={op.id}>
                {i ? <Sep /> : null}
                <Pulsable
                  onPress={() => alElegir(op)}
                  disabled={ocupada !== null}
                  selected={f.estado === "elegida"}
                  label={`${op.nombre}. ${f.sub}`}
                  style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 16, paddingVertical: 12, minHeight: 64 }}
                >
                  <MarcaVista marca={marcaOpcion(op)} />
                  <View style={{ flex: 1 }}>
                    <Tx v="fila">{op.nombre}</Tx>
                    <Tx v="p14" c="t2">
                      {f.sub}
                    </Tx>
                  </View>
                  {f.estado === "conectando" ? <ActivityIndicator color={t.t2} /> : <Icono n={f.estado === "elegida" ? "ok" : "chev"} size={f.estado === "elegida" ? 20 : 16} color={f.estado === "elegida" ? t.acc : t.t3} />}
                </Pulsable>
              </View>
            );
          })}
        </Lista>
      ) : (
        <Tx c="t2" style={{ textAlign: "center" }}>
          Tu servidor no ofrece ningún modelo. Actualízalo y vuelve a abrir la app.
        </Tx>
      )}
      {fallo ? (
        <View style={{ marginTop: 14, marginHorizontal: 4 }}>
          <Linea tipo="error">{fallo}</Linea>
        </View>
      ) : null}
    </Pagina>
  );
}
