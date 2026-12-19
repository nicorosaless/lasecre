// Para `node --test` y `scripts/probar-cliente.mjs`: los módulos de `src/api`
// se importan sin extensión (como esperan Metro y tsc), y Node la necesita.
// Si un import relativo sin extensión no resuelve, se prueba con `.ts`.
import { registerHooks } from "node:module";

registerHooks({
  resolve(especificador, contexto, siguiente) {
    try {
      return siguiente(especificador, contexto);
    } catch (fallo) {
      if (/^\.\.?\//.test(especificador) && !/\.[cm]?[jt]sx?$/.test(especificador)) {
        return siguiente(`${especificador}.ts`, contexto);
      }
      throw fallo;
    }
  },
});
