/** Errores tipados del cliente. Sin React Native: los usan la cola y el SSE en Node. */

/** No hubo respuesta: sin red, DNS, Tailscale caído o se agotó el tiempo. Se reintenta. */
export class SinRed extends Error {
  readonly motivo: "red" | "tiempo";
  constructor(mensaje = "Sin conexión con tu máquina", motivo: "red" | "tiempo" = "red") {
    super(mensaje);
    this.name = "SinRed";
    this.motivo = motivo;
  }
}

/**
 * 401 o 403. Con 401 el token ya no vale (revocado o caducado a los 30 días sin uso):
 * la sesión se da por perdida. Un 403 es la red o el dueño (cajita.permitido), no el token.
 */
export class NoAutorizado extends Error {
  readonly estado: 401 | 403;
  readonly revocado: boolean;
  constructor(estado: 401 | 403, mensaje?: string) {
    super(mensaje ?? (estado === 401 ? "Este iPhone ya no está emparejado" : "No permitido desde esta red"));
    this.name = "NoAutorizado";
    this.estado = estado;
    this.revocado = estado === 401;
  }
}

/** Cualquier otra respuesta que no sea 2xx. `message` es el `error` del cuerpo si lo trae. */
export class Servidor extends Error {
  readonly estado: number;
  readonly cuerpo: unknown;
  constructor(estado: number, mensaje: string, cuerpo?: unknown) {
    super(mensaje);
    this.name = "Servidor";
    this.estado = estado;
    this.cuerpo = cuerpo;
  }
}
