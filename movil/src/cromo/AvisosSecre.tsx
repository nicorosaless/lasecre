import { useEffect, useRef } from "react";

import { alCambioApp, avisarDeshecho, msDeshacer } from "../estado/cambiosApp";
import { useModo } from "../estado/modo";
import { useClienteReal } from "../estado/real";
import { CROMO } from "../tema/tokens";
import { toque } from "../ui/base";
import { useAviso } from "../ui/aviso";

const uid = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;

/**
 * Lo que la secre cambia de la app sale aquí, encima de las pestañas, con «Deshacer» mientras
 * quepa (`docs/lasecre/contratos-app.md` § 3). El cambio ya se ve: `estado/real.tsx` recarga lo
 * que tocó al recibir el evento.
 */
export function AvisosSecre() {
  const [nodo, avisar] = useAviso(CROMO.compositorAbajo);
  const cliente = useClienteReal();
  const { demo } = useModo();
  const ref = useRef({ cliente, demo });
  ref.current = { cliente, demo };
  useEffect(
    () =>
      alCambioApp((c) => {
        const ms = msDeshacer(c, Date.now());
        avisar(
          c.texto,
          ms > 0
            ? () => {
                toque();
                const { cliente: cl, demo: d } = ref.current;
                if (d || !cl) {
                  avisarDeshecho(c.id);
                  avisar("Lo he dejado como estaba.");
                  return;
                }
                cl.deshacerCambio(c.id, uid()).then(
                  (r) => avisar(r.texto || "Lo he dejado como estaba."),
                  () => avisar("Ya no se puede deshacer."),
                );
              }
            : undefined,
          ms || 5000,
        );
      }),
    [avisar],
  );
  return nodo;
}
