#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""
obj2mf3.py - Convierte un OBJ texturizado (OBJ + MTL + PNG) en un 3MF multicolor
listo para Bambu Studio / OrcaSlicer / PrusaSlicer (pintado por extrusor).

Ficheros necesarios (en la misma carpeta):
  modelo.obj      -> malla con coordenadas UV (líneas vt)
  material.mtl    -> el que referencia el OBJ (mtllib); de él se lee map_Kd
  textura.png     -> la imagen de color (map_Kd). Las de metallic/roughness/normal
                     NO se usan: un slicer no las aprovecha.

Uso:
  python3 obj2mf3.py modelo.obj
  python3 obj2mf3.py modelo.obj -c 4 -t 150000 -H 100 -o trofeo.3mf
  python3 obj2mf3.py modelo.obj --textura otra.png      (si no quieres usar el MTL)

Opciones:
  -c / --colores     nº de colores = nº de filamentos (por defecto 4)
  -t / --triangulos  reducir la malla a N triángulos (0 = no reducir; por defecto 150000)
  -H / --altura      lado más largo del modelo en mm (por defecto 100)
  --no-girar         no convertir de Y-arriba (habitual en OBJ) a Z-arriba
  --obj-color        además, guarda un OBJ+MTL con un material por color
  -o / --salida      fichero 3MF de salida (por defecto <modelo>.3mf)

Además del 3MF, siempre escribe <modelo>_colores.txt con la lista de colores
generados (extrusor, código hex, nombre aproximado y % de uso).

Dependencias:
  pip install numpy pillow scipy fast-simplification
  (fast-simplification solo hace falta si reduces la malla)
"""
import argparse, colorsys, io, os, sys, zipfile
import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None


# ---------------------------------------------------------------- lectura OBJ
def leer_obj(path):
    vs, vts, fv, ft = [], [], [], []
    mtllib = None
    with open(path, encoding='utf-8', errors='replace') as fh:
        for line in fh:
            if line.startswith('v '):
                vs.append([float(x) for x in line.split()[1:4]])  # ignora color de vértice
            elif line.startswith('vt '):
                vts.append([float(x) for x in line.split()[1:3]])  # ignora la w opcional
            elif line.startswith('f '):
                partes = line.split()[1:]
                iv, it = [], []
                for p in partes:
                    s = p.split('/')
                    iv.append(int(s[0]))
                    it.append(int(s[1]) if len(s) > 1 and s[1] else 0)
                for k in range(1, len(iv) - 1):  # triangula polígonos en abanico
                    fv.append((iv[0], iv[k], iv[k + 1]))
                    ft.append((it[0], it[k], it[k + 1]))
            elif line.startswith('mtllib '):
                mtllib = line.split(None, 1)[1].strip()
    if not vts:
        sys.exit('ERROR: el OBJ no tiene coordenadas UV (vt); no se puede leer el color de la textura.')
    V = np.array(vs, dtype=np.float64)
    T = np.array(vts, dtype=np.float64)
    Fv = np.array(fv, dtype=np.int64)
    Ft = np.array(ft, dtype=np.int64)
    if (Ft == 0).any():
        sys.exit('ERROR: hay caras sin índice de UV.')
    # índices OBJ: 1-based, negativos = relativos al final
    Fv = np.where(Fv > 0, Fv - 1, len(V) + Fv)
    Ft = np.where(Ft > 0, Ft - 1, len(T) + Ft)
    return V, T, Fv, Ft, mtllib


def textura_desde_mtl(obj_path, mtllib):
    if not mtllib:
        return None
    mtl = os.path.join(os.path.dirname(os.path.abspath(obj_path)), mtllib)
    if not os.path.exists(mtl):
        return None
    with open(mtl, encoding='utf-8', errors='replace') as fh:
        for line in fh:
            if line.strip().lower().startswith('map_kd'):
                nombre = line.split()[-1]  # ignora opciones tipo -s, -o
                return os.path.join(os.path.dirname(mtl), nombre)
    return None


# ---------------------------------------------------------------- color
def kmeans(X, k, iters=30, seed=0):
    rng = np.random.default_rng(seed)
    # inicialización k-means++
    C = [X[rng.integers(len(X))]]
    for _ in range(1, k):
        d = np.min(((X[:, None] - np.array(C)[None]) ** 2).sum(-1), 1)
        s = d.sum()
        # menos colores distintos que k: repite un centro (dará clúster vacío, ya contemplado)
        C.append(C[-1] if s == 0 else X[rng.choice(len(X), p=d / s)])
    C = np.array(C)
    for _ in range(iters):
        lab = ((X[:, None] - C[None]) ** 2).sum(-1).argmin(1)
        nuevo = np.array([X[lab == j].mean(0) if (lab == j).any() else C[j] for j in range(k)])
        if np.allclose(nuevo, C, atol=1e-5):
            break
        C = nuevo
    return C


def asignar(X, C, bloque=2_000_000):
    out = np.empty(len(X), np.int64)
    for i in range(0, len(X), bloque):
        out[i:i + bloque] = ((X[i:i + bloque, None] - C[None]) ** 2).sum(-1).argmin(1)
    return out


def colorear(T, Ft, img, k):
    H, W, _ = img.shape

    def muestra(uv):
        x = np.clip((uv[:, 0] % 1.0 * W).astype(int), 0, W - 1)
        y = np.clip(((1 - uv[:, 1] % 1.0) * H).astype(int), 0, H - 1)
        return img[y, x]

    uv = T[Ft]
    c = uv.mean(1)
    puntos = [c] + [c + (uv[:, i] - c) * 0.66 for i in range(3)]  # centro + 3 interiores
    S = np.stack([muestra(p) for p in puntos], 1)                 # (n, 4, 3)
    X = S.reshape(-1, 3)
    rng = np.random.default_rng(0)
    sub = X[rng.choice(len(X), min(len(X), 200_000), replace=False)]
    C = kmeans(sub, k)
    lab = asignar(X, C).reshape(-1, 4)
    tri = np.stack([(lab == j).sum(1) for j in range(k)], 1).argmax(1)
    orden = np.argsort(-np.bincount(tri, minlength=k))  # extrusor 1 = color más usado
    remap = np.empty(k, int); remap[orden] = np.arange(k)
    return remap[tri], C[orden]


def limpiar(F, tri, k, pasadas=3):
    """Quita triángulos sueltos de un color rodeados de otro."""
    import scipy.sparse as sp
    n = len(F)
    A = sp.csr_matrix((np.ones(3 * n), (np.repeat(np.arange(n), 3), F.ravel())), shape=(n, F.max() + 1))
    tri = tri.copy()
    for _ in range(pasadas):
        oh = sp.csr_matrix((np.ones(n), (np.arange(n), tri)), shape=(n, k))
        cnt = (A @ (A.T @ oh)).toarray()
        propio = cnt[np.arange(n), tri] / cnt.sum(1)
        mejor = cnt.argmax(1)
        cambia = (propio < 0.25) & (mejor != tri)
        if not cambia.any():
            break
        tri[cambia] = mejor[cambia]
    return tri


# ---------------------------------------------------------------- reducción
def reducir(V, F, tri, objetivo):
    import fast_simplification
    from scipy.spatial import cKDTree
    # soldar vértices duplicados
    _, idx, inv = np.unique(np.round(V, 6), axis=0, return_index=True, return_inverse=True)
    V2, F2 = V[idx], inv.reshape(-1)[F]
    ok = (F2[:, 0] != F2[:, 1]) & (F2[:, 1] != F2[:, 2]) & (F2[:, 0] != F2[:, 2])
    F2, tri2 = F2[ok], tri[ok]
    if objetivo >= len(F2):
        return V2, F2, tri2
    Vd, Fd = fast_simplification.simplify(V2.astype(np.float32), F2.astype(np.int32),
                                          target_reduction=1 - objetivo / len(F2), agg=7)
    Vd, Fd = Vd.astype(np.float64), Fd.astype(np.int64)
    # recolorear: 7 puntos por triángulo nuevo -> triángulo original más cercano -> votación
    arbol = cKDTree(V2[F2].mean(1))
    w = np.array([[1/3]*3, [.6, .2, .2], [.2, .6, .2], [.2, .2, .6], [.45, .45, .1], [.1, .45, .45], [.45, .1, .45]])
    pts = np.einsum('sk,nkd->nsd', w, Vd[Fd])
    _, nn = arbol.query(pts.reshape(-1, 3), workers=-1)
    lab = tri2[nn].reshape(len(Fd), -1)
    k = tri.max() + 1
    return Vd, Fd, np.stack([(lab == j).sum(1) for j in range(k)], 1).argmax(1)


# ---------------------------------------------------------------- escritura
def codigo_pintura(n):
    # codificación TriangleSelector (Prusa/Bambu/Orca): extrusor 1->"4", 2->"8", 3->"0C", 4->"1C"...
    return '%X' % (n << 2) if n < 3 else '%XC' % (n - 3)


def escribir_3mf(path, P, F, tri, C):
    k = len(C)
    hexcol = ['#%02X%02X%02X' % tuple((c * 255).round().astype(int)) for c in C]
    codigos = np.array([codigo_pintura(j + 1) for j in range(k)])
    b = io.StringIO()
    b.write('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<model unit="millimeter" xml:lang="en-US" '
            'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
            'xmlns:slic3rpe="http://schemas.slic3r.org/3mf/2017/06">\n'
            ' <resources>\n  <basematerials id="1">\n')
    for j, h in enumerate(hexcol):
        b.write(f'   <base name="Color {j+1}" displaycolor="{h}FF"/>\n')
    b.write('  </basematerials>\n  <object id="2" type="model" pid="1" pindex="0">\n   <mesh>\n    <vertices>\n')
    b.write('\n'.join('     <vertex x="%.4f" y="%.4f" z="%.4f"/>' % tuple(p) for p in P.tolist()))
    b.write('\n    </vertices>\n    <triangles>\n')
    b.write('\n'.join(
        f'     <triangle v1="{a}" v2="{c2}" v3="{d}" p1="{t}" paint_color="{s}" slic3rpe:mmu_segmentation="{s}"/>'
        for (a, c2, d), t, s in zip(F.tolist(), tri.tolist(), codigos[tri].tolist())))
    b.write('\n    </triangles>\n   </mesh>\n  </object>\n </resources>\n <build>\n  <item objectid="2"/>\n </build>\n</model>\n')
    ct = ('<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', ct)
        z.writestr('_rels/.rels', rels)
        z.writestr('3D/3dmodel.model', b.getvalue())
    return hexcol


def nombre_color(rgb):  # rgb en 0..1 -> nombre del color en español (por tono/claridad)
    h, s, v = colorsys.rgb_to_hsv(*(float(x) for x in rgb[:3]))
    h *= 360
    if s < 0.12:                                 # acromático
        return ('Negro' if v < 0.12 else 'Gris oscuro' if v < 0.38 else
                'Gris' if v < 0.62 else 'Gris claro' if v < 0.86 else 'Blanco')
    if 20 <= h < 50 and v > 0.7 and s < 0.5:     # cálido pálido
        return 'Beige'
    if 15 <= h < 50 and v < 0.6 and s > 0.25:    # naranja oscuro/apagado
        return 'Marrón'
    base = ('Rojo' if h < 15 or h >= 345 else 'Naranja' if h < 45 else
            'Amarillo' if h < 66 else 'Verde' if h < 160 else 'Cian' if h < 195 else
            'Azul' if h < 255 else 'Morado' if h < 290 else 'Magenta' if h < 330 else 'Rosa')
    if v < 0.4:
        return base + ' oscuro'
    if s < 0.4:
        return base + ' apagado'
    if v > 0.85 and s < 0.55:
        return base + ' claro'
    return base


def escribir_txt(path, obj, hexcol, C, tri):
    """Informe de texto con los colores generados: extrusor, hex, nombre y % de uso."""
    k = len(C)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(f'Colores generados para {os.path.basename(obj)}\n')
        f.write('(generado por obj2mf3.py)\n\n')
        f.write('Extrusor  Hex       Nombre          Uso\n')
        f.write('--------  --------  --------------  ------\n')
        for j in range(k):
            pct = (tri == j).mean() * 100
            f.write(f'{j+1:<8}  {hexcol[j]:<8}  {nombre_color(C[j]):<14}  {pct:5.1f}%\n')


def escribir_obj_color(base, P, F, tri, C):
    nombre = os.path.basename(base)
    with open(base + '.mtl', 'w') as m:
        for j, c in enumerate(C):
            m.write(f'newmtl color{j+1}\nKd {c[0]:.4f} {c[1]:.4f} {c[2]:.4f}\n\n')
    with open(base + '.obj', 'w') as o:
        o.write(f'mtllib {nombre}.mtl\n')
        o.write('\n'.join('v %.4f %.4f %.4f' % tuple(p) for p in P.tolist()) + '\n')
        for j in range(len(C)):
            sel = F[tri == j] + 1
            if len(sel):
                o.write(f'usemtl color{j+1}\n')
                o.write('\n'.join('f %d %d %d' % tuple(f) for f in sel.tolist()) + '\n')


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description='OBJ texturizado -> 3MF multicolor para slicer')
    ap.add_argument('obj')
    ap.add_argument('--textura', help='PNG/JPG de color (por defecto, el map_Kd del MTL)')
    ap.add_argument('-c', '--colores', type=int, default=4)
    ap.add_argument('-t', '--triangulos', type=int, default=150000)
    ap.add_argument('-H', '--altura', type=float, default=100.0)
    ap.add_argument('--no-girar', action='store_true')
    ap.add_argument('--obj-color', action='store_true')
    ap.add_argument('-o', '--salida')
    a = ap.parse_args()

    if not 1 <= a.colores <= 16:
        sys.exit('ERROR: --colores debe estar entre 1 y 16')
    salida = a.salida or os.path.splitext(a.obj)[0] + '.3mf'

    print('Leyendo OBJ...')
    V, T, Fv, Ft, mtllib = leer_obj(a.obj)
    print(f'  {len(V)} vértices, {len(Fv)} triángulos')

    tex = a.textura or textura_desde_mtl(a.obj, mtllib)
    if not tex or not os.path.exists(tex):
        sys.exit(f'ERROR: no encuentro la textura ({tex}). Pásala con --textura fichero.png')
    print(f'Textura: {tex}')
    img = np.asarray(Image.open(tex).convert('RGB')).astype(np.float32) / 255

    print(f'Calculando {a.colores} colores...')
    tri, C = colorear(T, Ft, img, a.colores)
    del T, Ft, img

    if a.triangulos and a.triangulos < len(Fv):
        print(f'Reduciendo malla a {a.triangulos} triángulos...')
        V, Fv, tri = reducir(V, Fv, tri, a.triangulos)
    print('Limpiando triángulos sueltos...')
    tri = limpiar(Fv, tri, a.colores)

    P = V if a.no_girar else np.stack([V[:, 0], -V[:, 2], V[:, 1]], 1)  # Y-arriba -> Z-arriba
    P = P - P.min(0)
    P *= a.altura / P.max()
    P[:, :2] -= P[:, :2].max(0) / 2

    hexcol = escribir_3mf(salida, P, Fv, tri, C)
    txt = os.path.splitext(a.obj)[0] + '_colores.txt'
    escribir_txt(txt, a.obj, hexcol, C, tri)
    if a.obj_color:
        escribir_obj_color(os.path.splitext(salida)[0] + '_color', P, Fv, tri, C)

    print(f'\nHecho: {salida}  ({len(Fv)} triángulos, {P.max(0)[0]-P.min(0)[0]:.1f} x '
          f'{P.max(0)[1]-P.min(0)[1]:.1f} x {P.max(0)[2]:.1f} mm)')
    for j, h in enumerate(hexcol):
        print(f'  Extrusor {j+1}: {h}  {nombre_color(C[j])}  {(tri == j).mean()*100:5.1f} %')
    print(f'Lista de colores: {txt}')


if __name__ == '__main__':
    main()
