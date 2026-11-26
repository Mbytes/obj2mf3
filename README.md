# obj2mf3

Convierte un **OBJ texturizado** (OBJ + MTL + PNG) en un **3MF multicolor** listo para
imprimir por extrusor/AMS en **Bambu Studio**, **OrcaSlicer** o **PrusaSlicer**.

El color de la textura se reduce a *N* colores (= *N* filamentos) con *k‑means* y cada
triángulo de la malla se "pinta" con el filamento más adecuado, usando la misma
codificación de pintura que guardan esos slicers (`paint_color` para Bambu/Orca y
`slic3rpe:mmu_segmentation` para Prusa, ambas escritas a la vez).

> No hace falta un slicer para generar el 3MF: el script escribe el paquete 3MF directamente.

---

## Requisitos

- **Python 3.8+**
- Paquetes de Python (ver [`requirements.txt`](requirements.txt)):

  | Paquete | Para qué | ¿Obligatorio? |
  |---|---|---|
  | `numpy` | cálculo de malla y color | sí |
  | `pillow` | leer la textura (PNG/JPG) | sí |
  | `scipy` | limpiar islas de color y recolorear tras simplificar | sí |
  | `fast-simplification` | reducir el nº de triángulos (`-t`) | solo si reduces la malla |

Instalación:

```bash
pip install -r requirements.txt
# o, mínimo sin reducción de malla:
pip install numpy pillow scipy
```

## Ficheros de entrada

En la misma carpeta necesitas:

- `modelo.obj` — malla **con coordenadas UV** (líneas `vt`). Sin UV no se puede leer el color.
- `material.mtl` — el que referencia el OBJ (`mtllib`); de él se lee `map_Kd`.
- `textura.png` — la imagen de color (`map_Kd`).

Los mapas *metallic* / *roughness* / *normal* **no se usan**: un slicer no los aprovecha.

## Uso

```bash
python3 obj2mf3.py modelo.obj
python3 obj2mf3.py modelo.obj -c 4 -t 150000 -H 100 -o trofeo.3mf
python3 obj2mf3.py modelo.obj --textura otra.png      # si no quieres usar el MTL
```

### Opciones

| Opción | Descripción | Por defecto |
|---|---|---|
| `-c`, `--colores` | nº de colores = nº de filamentos (1–16) | `4` |
| `-t`, `--triangulos` | reduce la malla a *N* triángulos (`0` = no reducir) | `150000` |
| `-H`, `--altura` | lado más largo del modelo, en mm | `100` |
| `--textura FICHERO` | PNG/JPG de color (si no, el `map_Kd` del MTL) | — |
| `--no-girar` | no convertir de Y‑arriba (típico en OBJ) a Z‑arriba | — |
| `--obj-color` | además, guarda un `OBJ`+`MTL` con un material por color | — |
| `-o`, `--salida` | fichero 3MF de salida | `<modelo>.3mf` |

### Salida

- Un `.3mf` con la malla, un color base por filamento y la pintura por triángulo.
- **`<modelo>_colores.txt`** (siempre): la lista de colores generados, con el número de
  extrusor, el **código hex**, un **nombre** de color aproximado y el **% de uso**. Ejemplo:

  ```
  Colores generados para modelo.obj
  (generado por obj2mf3.py)

  Extrusor  Hex       Nombre          Uso
  --------  --------  --------------  ------
  1         #3B5B7A   Azul marino      42.1%
  2         #8A1F1F   Rojo oscuro      28.0%
  3         #D9C27A   Beige            19.4%
  4         #2E2E2E   Gris oscuro      10.5%
  ```

- Por consola: dimensiones finales y el **% de superficie de cada extrusor** (el extrusor 1
  es siempre el color más usado).
- Con `--obj-color`, además un `OBJ`+`MTL` agrupado por color (útil para revisar en otras apps).

El modelo se orienta con Z arriba, se centra en XY y se apoya sobre la bandeja; el lado más
largo se escala a `--altura` mm.

## Cómo funciona (resumen)

1. **Lee** el OBJ (vértices, UV y caras; triangula polígonos; admite índices negativos y color de vértice).
2. **Muestrea** la textura en varios puntos por triángulo y agrupa los colores con *k‑means++*.
3. **Asigna** a cada triángulo el filamento dominante y ordena los extrusores por uso.
4. **Limpia** triángulos sueltos rodeados de otro color.
5. (Opcional) **Reduce** la malla con `fast-simplification` y recolorea por vecino más cercano.
6. **Escribe** el 3MF con la codificación de pintura de Bambu/Orca/Prusa.

## Notas y limitaciones

- El OBJ **debe** tener coordenadas UV; si no, el script aborta con un error claro.
- El muestreo de textura usa el vecino más próximo (sin interpolación) y no pondera por
  área del triángulo: en mallas muy gruesas sobre texturas finas la clasificación puede
  perder detalle. Sube `-t` (más triángulos) o parte de una malla más densa si lo notas.
- Pensado y probado para Bambu Studio / OrcaSlicer / PrusaSlicer. Otros slicers pueden
  ignorar la pintura por triángulo.

## Licencia

[GPL‑3.0‑or‑later](LICENSE).
