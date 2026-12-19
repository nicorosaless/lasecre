/** Lo justo de `node:test` y `node:assert/strict` para tipar los tests sin @types/node. */
declare module "node:test" {
  export function test(nombre: string, fn: () => void | Promise<void>): void;
  export function test(nombre: string, opciones: { skip?: boolean | string }, fn: () => void | Promise<void>): void;
}
declare module "node:assert/strict" {
  function ok(valor: unknown, mensaje?: string): asserts valor;
  namespace ok {
    function ok(valor: unknown, mensaje?: string): asserts valor;
    function equal<T>(real: unknown, esperado: T, mensaje?: string): asserts real is T;
    function deepEqual<T>(real: unknown, esperado: T, mensaje?: string): asserts real is T;
    function notEqual(real: unknown, esperado: unknown, mensaje?: string): void;
    function throws(fn: () => unknown, esperado?: unknown): void;
    function rejects(p: Promise<unknown> | (() => Promise<unknown>), esperado?: unknown): Promise<void>;
    function match(texto: string, re: RegExp): void;
    function fail(mensaje?: string): never;
  }
  export default ok;
}
declare module "node:fs" {
  export function existsSync(ruta: URL | string): boolean;
  export function readFileSync(ruta: URL | string, codificacion: "utf8"): string;
  export function readdirSync(ruta: URL | string): string[];
  export function statSync(ruta: URL | string): { isDirectory(): boolean };
}
declare module "node:url" {
  export function fileURLToPath(url: URL | string): string;
}
declare module "node:path" {
  export function join(...partes: string[]): string;
  export function relative(desde: string, hasta: string): string;
  export function dirname(ruta: string): string;
}
