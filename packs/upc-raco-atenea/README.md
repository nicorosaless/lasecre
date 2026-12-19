# Racó FIB y Atenea (UPC)

Pack de referencia del contrato v1 de Automation Packs
(`docs/app-secre/automatizaciones-community.md`). Envuelve
`modulos/lasecre_upc/vigilante_raco.py` sin reimplementarlo.

## Qué hace

Avisa de bústies nuevas, plazos que se mueven y entregas a 48 h y 6 h en el
Racó (FIB) y en Atenea. Cierra el aviso cuando la fuente da la entrega por
hecha. Si falta la sesión, avisa como mucho una vez cada 24 h y no intenta
entrar.

El verificador responde si una entrega está hecha solo con lo que dice la
fuente: Atenea con `mod_assign_get_submission_status`; el Racó, solo si
`jo/practiques` trae `entregada` o `lliurada`. Si no hay dato, el resultado
es `desconocido`, nunca `pendiente` ni `hecho` inventados.

## Qué lee

- Racó: título, asignatura, grupo y fecha límite de `jo/practiques`.
- Atenea: cursos, nombre y fechas de cada tarea, y si está entregada.

## Qué no lee

- Enunciados, comentarios e introducciones.
- Adjuntos y ficheros entregados.
- Notas y foros.

## Qué necesita

- La app OAuth de la FIB autorizada (entrada `raco-oauth-fib` de `pw`).
- Un token de servicios web de Atenea (entrada `atenea-ws-token`, se pide con
  la tarjeta de secreto de la app).

El pack nunca ve estos valores: el runtime los mete en el cliente que le
inyecta, limitado a GET en `api.fib.upc.edu` y a funciones `*_get_*` en
`atenea.upc.edu`.

## Qué no hace nunca

Iniciar sesión, abrir un navegador o escribir en el Racó o en Atenea.

## Cómo probarlo

```
python -m lasecre.packs comprobar upc-raco-atenea
```

Corre las diez comprobaciones del gate, incluidas las pruebas de
`tests/test_pack.py` con la red cortada. Contra la API real, sin avisar ni
guardar estado: `scripts/secre-vigilante-raco.py --seco`.
