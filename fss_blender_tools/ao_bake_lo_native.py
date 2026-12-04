"""LO and GI by FSS OptiX: the job's LO scene and each master's target as the baker's blocks (LO baker journal
docs/journal/20261202.optix-lo-baker.md, Sessions 7 and 8; Glider plan doc/plan/PLAN-20261202.optix-lo-baker.md).

Loaded by ao_bake_lo.py in the second Blender; the export of the prototype's input scripts (tests/lo_optix/
lo_optix_input.py and lo_optix_colour.py), made from the Cycles path's own scene so both bake the same thing:

- The LO scene, once per job (scene_args): every object of ao_bake_lo.lo_scene (S['static']) as its evaluated
  triangles in object space, with corner normals, a kind (Light Portal, decal) and a material; each surface's colour
  and alpha as lo_material reads them (what feeds the Principled BSDF's Base Color before the MSFS .Apply AO Group, and
  its Alpha), evaluated into small stack programs (Evaluator, Program); the UV maps' and colour attributes' corners
  those programs read, from the LO scene's own meshes; the images as linear half floats. A material without a
  Principled BSDF is the fallback grey, as lo_material's. A node the evaluator does not know leaves the Principled
  BSDF's own default colour and alpha (listed in the log).
- A master, per LO item (target_args): its core and skirt pieces in the LO scene's space as the job's frame places
  them, each naming the triangle of the view's source object it lies on; each view (views_of: a copy, a pose) with the
  transform that places the pieces, the source, the objects it shows (movers where they stand, the Light Occluders as the
  item's) at their placements of the view's frame, the copy and Most Lit; the combine, the paths and the seed.

The baker's settings: the job's bounces (Cycles' max and diffuse bounces), 64 transparent bounces (lo_scene's),
Russian roulette from bounce 3 (Session 6's path), the grey, Loss Scale (decision 36, Surface Colour only), and the
cast of Blender's selected-to-active (core.EXTRUSION, core.RAY_DISTANCE).
"""

import math
import time

import bpy
import numpy as np

REC709 = (0.2126, 0.7152, 0.0722)  # Cycles' colour to float conversion
EXTENSIONS = dict(REPEAT=0, EXTEND=1, CLIP=2, MIRROR=3)
MAX_TRANSPARENT = 64  # lo_scene's transparent_max_bounces
ROULETTE_FROM = 3
PROGRAM_STACK = 16  # AoBakeProtocol.h, loProgramStack
MISSING_ATTR = 0.0  # Cycles: a Color Attribute node whose attribute the mesh lacks gives 0
MAGENTA = (1.0, 0.0, 1.0, 1.0)  # Cycles' colour of an image it cannot load

# the stack program's operations (AoBakeProtocol.h, LoOp)
OP_CONST, OP_UV, OP_IMAGE, OP_ATTR, OP_ADD, OP_SUB, OP_MUL, OP_DIV, OP_SQRT, OP_GT, OP_LT, OP_CMP, OP_CLAMP, \
    OP_MIN, OP_MAX, OP_POW, OP_SMOOTH, OP_END = range(18)


class Unknown(Exception):
    pass


# ---------------------------------------------------------------------------------------------------------------------
# The materials as expressions (lo_optix_colour.py)
# ---------------------------------------------------------------------------------------------------------------------

def is_num(x):
    return isinstance(x, float)


def fold(op, *a):
    """A scalar expression, folded when its operands are numbers."""
    if all(is_num(x) for x in a):
        x = a
        if op == 'add':
            return x[0] + x[1]
        if op == 'sub':
            return x[0] - x[1]
        if op == 'mul':
            return x[0] * x[1]
        if op == 'div':
            return x[0] / x[1] if x[1] != 0 else 0.0
        if op == 'sqrt':
            return math.sqrt(x[0]) if x[0] > 0 else 0.0
        if op == 'gt':
            return 1.0 if x[0] > x[1] else 0.0
        if op == 'lt':
            return 1.0 if x[0] < x[1] else 0.0
        if op == 'cmp':
            return 1.0 if abs(x[0] - x[1]) <= max(x[2], 1e-5) else 0.0
        if op == 'clamp':
            return min(max(x[0], x[1]), x[2])
        if op == 'min':
            return min(x[0], x[1])
        if op == 'max':
            return max(x[0], x[1])
        if op == 'pow':
            return x[0] ** x[1] if x[0] > 0 else 0.0
        if op == 'smooth':
            t = min(max(x[0], 0.0), 1.0)
            return t * t * (3 - 2 * t)
        raise Unknown(op)
    if op == 'mul':
        for i, j in ((0, 1), (1, 0)):
            if is_num(a[i]):
                if a[i] == 0.0:
                    return 0.0
                if a[i] == 1.0:
                    return a[j]
    if op == 'add':
        for i, j in ((0, 1), (1, 0)):
            if is_num(a[i]) and a[i] == 0.0:
                return a[j]
    if op == 'sub' and is_num(a[1]) and a[1] == 0.0:
        return a[0]
    if op == 'div' and is_num(a[1]) and a[1] == 1.0:
        return a[0]
    return (op,) + tuple(a)


def mix(f, a, b):
    if is_num(f):
        if f <= 0.0:
            return a
        if f >= 1.0:
            return b
    return fold('add', fold('mul', fold('sub', 1.0, f), a), fold('mul', f, b))


class Evaluator:
    """Evaluates sockets of a material's node tree into lists of scalar expressions (float: 1, vector: 3, colour: 4)."""

    def __init__(self):
        self.images = {}   # image name -> (index, image, interpolation, extension)
        self.uvmaps = []   # UV map names ('' the render map)
        self.attrs = []    # colour attribute names ('' the render one)
        self.obj = None    # the object an Attribute node of type Object reads (the LO scene's copy, as Cycles renders)

    def socket(self, sock, ctx):
        if sock.is_linked:
            link = sock.links[0]
            if link.is_muted:
                return self.default(sock)
            val, kind = self.output(link.from_socket, ctx)
            return self.convert(val, kind, self.kind(sock))
        return self.default(sock)

    @staticmethod
    def kind(sock):
        t = sock.type
        if t in ('VALUE', 'INT', 'BOOLEAN'):
            return 'f'
        if t == 'RGBA':
            return 'c'
        if t == 'VECTOR':
            return 'v'
        if t == 'SHADER':
            return 's'
        raise Unknown(f'socket type {t}')

    def default(self, sock):
        k = self.kind(sock)
        v = sock.default_value
        if k == 'f':
            return [float(v)]
        vals = [float(x) for x in v]
        if k == 'c':
            return (vals + [1.0])[:4]
        return (vals + [0.0, 0.0])[:3]

    @staticmethod
    def convert(val, src, dst):
        if src == dst:
            return val
        if src == 'f':
            if dst == 'c':
                return [val[0], val[0], val[0], 1.0]
            return [val[0]] * 3
        if src == 'c':
            if dst == 'f':
                if val[0] == val[1] == val[2]:
                    return [val[0]]
                r = 0.0
                for w, x in zip(REC709, val[:3]):
                    r = fold('add', r, fold('mul', w, x))
                return [r]
            return val[:3]
        if src == 'v':
            if dst == 'f':  # Cycles: the average of the vector's components
                return [fold('mul', fold('add', fold('add', val[0], val[1]), val[2]), 1.0 / 3.0)]
            return val[:3] + [1.0]
        raise Unknown(f'conversion {src} to {dst}')

    def output(self, out, ctx):
        """(value, kind) of a node's output socket."""
        node = out.node
        t = node.type
        kind = self.kind(out)
        name = out.name
        if t == 'REROUTE':
            return self.socket(node.inputs[0], ctx), self.kind(node.inputs[0])
        if t == 'GROUP_INPUT':
            if not ctx:
                raise Unknown('group input outside a group')
            gnode, rest = ctx[-1], ctx[:-1]
            idx = list(node.outputs).index(out)
            return self.socket(gnode.inputs[idx], rest), self.kind(gnode.inputs[idx])
        if t == 'GROUP':
            tree = node.node_tree
            if tree is None:
                raise Unknown('group without a tree')
            gout = next((n for n in tree.nodes if n.type == 'GROUP_OUTPUT' and n.is_active_output), None)
            if gout is None:
                gout = next(n for n in tree.nodes if n.type == 'GROUP_OUTPUT')
            idx = list(node.outputs).index(out)
            sock = gout.inputs[idx]
            return self.socket(sock, ctx + (node,)), self.kind(sock)
        if t == 'RGB':
            return [float(x) for x in out.default_value][:4], 'c'
        if t == 'VALUE':
            return [float(out.default_value)], 'f'
        if t == 'TEX_IMAGE':
            return self.tex_image(node, name, ctx), kind
        if t == 'VERTEX_COLOR':
            a = self.attr(node.layer_name)
            if name == 'Color':
                return [('attr', a, 0), ('attr', a, 1), ('attr', a, 2), 1.0], 'c'
            return [('attr', a, 3)], 'f'
        if t == 'UVMAP':
            if node.from_instancer:
                raise Unknown('UV Map from instancer')
            m = self.uvmap(node.uv_map)
            return [('uv', m, 0), ('uv', m, 1), 0.0], 'v'
        if t == 'MATH':
            return [self.math(node, ctx)], 'f'
        if t == 'VECT_MATH':
            return self.vect_math(node, ctx), kind
        if t == 'MIX_RGB':
            f = self.socket(node.inputs[0], ctx)[0]
            r = self.lazy_blend(node.blend_type, f, node.inputs[1], node.inputs[2], ctx)
            if node.use_clamp:
                r = [fold('clamp', x, 0.0, 1.0) for x in r[:3]] + [r[3]]
            return r, 'c'
        if t == 'MIX':
            return self.mix_node(node, ctx), kind
        if t == 'SEPARATE_COLOR':
            if node.mode != 'RGB':
                raise Unknown(f'Separate Color {node.mode}')
            c = self.socket(node.inputs[0], ctx)
            return [c[list(node.outputs).index(out)]], 'f'
        if t == 'COMBINE_COLOR':
            if node.mode != 'RGB':
                raise Unknown(f'Combine Color {node.mode}')
            return [self.socket(node.inputs[i], ctx)[0] for i in range(3)] + [1.0], 'c'
        if t == 'SEPXYZ':
            v = self.socket(node.inputs[0], ctx)
            return [v[list(node.outputs).index(out)]], 'f'
        if t == 'COMBXYZ':
            return [self.socket(node.inputs[i], ctx)[0] for i in range(3)], 'v'
        if t == 'VECTOR_ROTATE':
            return self.rotate(node, ctx), 'v'
        if t == 'MAP_RANGE':
            return self.map_range(node, ctx), kind
        if t == 'CLAMP':
            if node.clamp_type != 'MINMAX':
                raise Unknown('Clamp RANGE')
            v, lo, hi = (self.socket(node.inputs[k], ctx)[0] for k in ('Value', 'Min', 'Max'))
            return [fold('clamp', v, lo, hi)], 'f'
        if t == 'ATTRIBUTE':
            return self.attribute(node, name), kind
        raise Unknown(f'node {t}')

    def attribute(self, node, name):
        """An Attribute node of type Object: the LO object's custom property or property path (Cycles' lookup)."""
        an = node.attribute_name
        if node.attribute_type != 'OBJECT' or self.obj is None:
            raise Unknown(f'Attribute {node.attribute_type} {an!r}')
        o = self.obj
        if an in o.keys():
            v = o[an]
        elif o.data is not None and an in o.data.keys():
            v = o.data[an]
        else:
            try:
                v = o.path_resolve(an)
            except ValueError:
                v = None
        if v is None:
            vals = [0.0, 0.0, 0.0, 0.0]
        elif hasattr(v, '__len__'):
            vals = ([float(x) for x in v] + [0.0, 0.0, 0.0])[:3]
            vals.append(1.0)
        else:
            vals = [float(v)] * 3 + [1.0]
        if name == 'Fac':
            return [vals[0] if not hasattr(v, '__len__') else (vals[0] + vals[1] + vals[2]) / 3.0]
        if name == 'Vector':
            return vals[:3]
        if name == 'Alpha':
            return [1.0]
        return vals

    def uvmap(self, name):
        if name not in self.uvmaps:
            self.uvmaps.append(name)
        return self.uvmaps.index(name)

    def attr(self, name):
        if name not in self.attrs:
            self.attrs.append(name)
        return self.attrs.index(name)

    def tex_image(self, node, name, ctx):
        im = node.image
        if im is None:  # Cycles: a missing image is magenta
            return list(MAGENTA) if name == 'Color' else [1.0]
        if node.projection != 'FLAT':
            raise Unknown(f'image projection {node.projection}')
        vec = node.inputs['Vector']
        if vec.is_linked:
            uv = self.socket(vec, ctx)
        else:
            m = self.uvmap('')
            uv = [('uv', m, 0), ('uv', m, 1), 0.0]
        if im.name not in self.images:
            self.images[im.name] = (len(self.images), im, node.interpolation, node.extension)
        else:
            _i, _im, interp, ext = self.images[im.name]
            if (interp, ext) != (node.interpolation, node.extension):
                raise Unknown(f'image {im.name} sampled two ways')
        i = self.images[im.name][0]
        if name == 'Color':
            return [('img', i, uv[0], uv[1], c) for c in range(3)] + [1.0]
        return [('img', i, uv[0], uv[1], 3)]

    def math(self, node, ctx):
        op = node.operation
        ins = [s for s in node.inputs if s.enabled]
        v = [self.socket(s, ctx)[0] for s in ins]
        simple = dict(ADD='add', SUBTRACT='sub', MULTIPLY='mul', DIVIDE='div', GREATER_THAN='gt', LESS_THAN='lt',
                      MINIMUM='min', MAXIMUM='max', POWER='pow')
        if op in simple:
            r = fold(simple[op], v[0], v[1])
        elif op == 'SQRT':
            r = fold('sqrt', v[0])
        elif op == 'COMPARE':
            r = fold('cmp', v[0], v[1], v[2])
        elif op == 'RADIANS':
            r = fold('mul', v[0], math.pi / 180.0)
        elif op == 'MULTIPLY_ADD':
            r = fold('add', fold('mul', v[0], v[1]), v[2])
        else:
            raise Unknown(f'Math {op}')
        if node.use_clamp:
            r = fold('clamp', r, 0.0, 1.0)
        return r

    def vect_math(self, node, ctx):
        op = node.operation
        a = self.socket(node.inputs[0], ctx)
        b = self.socket(node.inputs[1], ctx)
        f = dict(ADD='add', SUBTRACT='sub', MULTIPLY='mul', DIVIDE='div')
        if op in f:
            return [fold(f[op], x, y) for x, y in zip(a, b)]
        if op == 'SCALE':
            s = self.socket(node.inputs['Scale'], ctx)[0]
            return [fold('mul', x, s) for x in a]
        raise Unknown(f'Vector Math {op}')

    def lazy_blend(self, bt, f, sa, sb, ctx):
        """A colour blend that evaluates only the input a constant factor picks."""
        if is_num(f) and f <= 0.0 and bt in ('MIX', 'MULTIPLY', 'ADD'):
            return self.socket(sa, ctx)
        if is_num(f) and f >= 1.0 and bt == 'MIX':
            a = self.socket(sa, ctx)
            return self.socket(sb, ctx)[:3] + [a[3]]
        return self.blend(bt, f, self.socket(sa, ctx), self.socket(sb, ctx))

    @staticmethod
    def blend(bt, f, a, b):
        if bt == 'MIX':
            return [mix(f, x, y) for x, y in zip(a[:3], b[:3])] + [a[3]]
        if bt == 'MULTIPLY':
            return [mix(f, x, fold('mul', x, y)) for x, y in zip(a[:3], b[:3])] + [a[3]]
        if bt == 'ADD':
            return [fold('add', x, fold('mul', f, y)) for x, y in zip(a[:3], b[:3])] + [a[3]]
        raise Unknown(f'blend {bt}')

    def mix_node(self, node, ctx):
        dt = node.data_type
        ins = [s for s in node.inputs if s.enabled]
        f = self.socket(ins[0], ctx)[0]
        if node.clamp_factor:
            f = fold('clamp', f, 0.0, 1.0)
        if dt == 'RGBA':
            r = self.lazy_blend(node.blend_type, f, ins[1], ins[2], ctx)
            if node.clamp_result:
                r = [fold('clamp', x, 0.0, 1.0) for x in r[:3]] + [r[3]]
            return r
        if dt == 'FLOAT':
            if is_num(f) and f <= 0.0:
                return self.socket(ins[1], ctx)
            if is_num(f) and f >= 1.0:
                return self.socket(ins[2], ctx)
            return [mix(f, self.socket(ins[1], ctx)[0], self.socket(ins[2], ctx)[0])]
        raise Unknown(f'Mix {dt}')

    def rotate(self, node, ctx):
        if node.rotation_type not in ('Z_AXIS', 'AXIS_ANGLE') or node.invert:
            raise Unknown(f'Vector Rotate {node.rotation_type}')
        v = self.socket(node.inputs['Vector'], ctx)
        c = self.socket(node.inputs['Center'], ctx)
        ang = self.socket(node.inputs['Angle'], ctx)[0]
        if node.rotation_type == 'AXIS_ANGLE':
            ax = self.socket(node.inputs['Axis'], ctx)
            if not all(is_num(x) for x in ax) or abs(ax[0]) + abs(ax[1]) > 1e-9 or ax[2] <= 0:
                raise Unknown('Vector Rotate about another axis')
        if not is_num(ang):
            raise Unknown('Vector Rotate by a varying angle')
        p = [fold('sub', x, y) for x, y in zip(v, c)]
        co, si = math.cos(ang), math.sin(ang)
        x = fold('sub', fold('mul', co, p[0]), fold('mul', si, p[1]))
        y = fold('add', fold('mul', si, p[0]), fold('mul', co, p[1]))
        return [fold('add', x, c[0]), fold('add', y, c[1]), fold('add', p[2], c[2])]

    def map_range(self, node, ctx):
        if node.interpolation_type not in ('LINEAR', 'SMOOTHSTEP'):
            raise Unknown(f'Map Range {node.interpolation_type}')
        vec = node.data_type == 'FLOAT_VECTOR'
        ins = {s.identifier: s for s in node.inputs if s.enabled}
        n = 3 if vec else 1
        val = self.socket(ins['Vector' if vec else 'Value'], ctx)
        keys = (('From_Min_FLOAT3', 'From_Max_FLOAT3', 'To_Min_FLOAT3', 'To_Max_FLOAT3') if vec
                else ('From Min', 'From Max', 'To Min', 'To Max'))
        f0, f1, t0, t1 = (self.socket(ins[k], ctx) for k in keys)
        r = []
        for i in range(n):
            t = fold('div', fold('sub', val[i], f0[i]), fold('sub', f1[i], f0[i]))
            if node.interpolation_type == 'SMOOTHSTEP':
                t = fold('smooth', t)
            elif node.clamp:
                t = fold('clamp', t, 0.0, 1.0)
            r.append(fold('add', t0[i], fold('mul', t, fold('sub', t1[i], t0[i]))))
        return r


def surface(R, material, ev):
    """(colour [r, g, b], alpha, why) of an LO surface made from this material, as lo_material reads it (why: the node
    the evaluator does not know, the Principled BSDF's defaults then; '' when evaluated); None for the fallback grey
    (no material, no Principled BSDF)."""
    if material is None:
        return None
    p, _out = R.principled_of(material)
    if p is None:
        return None
    sock = p.inputs['Base Color']
    default = [float(x) for x in sock.default_value][:3]
    src = R._through_reroutes(sock)
    if src is not None and R._is_apply_ao(src.node):
        sock = src.node.inputs[0]  # before the MSFS material multiplies it by the occlusion
    asock = p.inputs['Alpha']
    try:
        col = ev.socket(sock, ())[:3]
        alpha = ev.socket(asock, ())[0]
    except Unknown as e:
        return default, float(asock.default_value), str(e)
    return col, alpha, ''


def srgb_to_linear(x):
    x = np.asarray(x, np.float64)
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


CHUNK_ROWS = 256  # Texels.write: the rows converted at a time

# An 8-bit image's texels as Blender gives them are one of 256 floats (k / 255, rounded to float32 one way or
# another): its sRGB decode is looked up instead of computed (srgb_to_linear's float64 power on every texel took 1.2 s
# per 4096 x 4096 image). Each chunk is checked to hold exactly the table's floats, else decoded as before, so the
# result is the same bit for bit.
_BYTE_FLOATS = (np.arange(256, dtype=np.float32) * np.float32(1.0 / 255.0),
                np.arange(256, dtype=np.float32) / np.float32(255.0))
_BYTE_LINEAR = tuple(srgb_to_linear(f).astype(np.float32) for f in _BYTE_FLOATS)


def _srgb_rows(rgb):
    """srgb_to_linear(rgb).astype(float32) of float32 rows, through the 256-entry tables when every value is one of
    their floats (an 8-bit image's)."""
    key = np.rint(rgb * np.float32(255.0)).clip(0, 255).astype(np.uint8)
    for floats, linear in zip(_BYTE_FLOATS, _BYTE_LINEAR):
        if np.array_equal(floats[key], rgb):
            return linear[key]
    return srgb_to_linear(rgb).astype(np.float32)


def _png_size(im):
    """(width, height) from a PNG file's header without loading the image (im.size loads all of it), or None: not a
    PNG file on disk (packed, generated, another format, unreadable)."""
    try:
        if im.source != 'FILE' or im.packed_file is not None:
            return None
        path = bpy.path.abspath(im.filepath, library=im.library)
        with open(path, 'rb') as f:
            head = f.read(24)
    except Exception:  # noqa: BLE001
        return None
    if len(head) < 24 or head[:8] != b'\x89PNG\r\n\x1a\n' or head[12:16] != b'IHDR':
        return None
    w, h = int.from_bytes(head[16:20], 'big'), int.from_bytes(head[20:24], 'big')
    return (w, h) if w > 0 and h > 0 else None


def _pixels(im, w, h):
    px = np.empty(w * h * 4, np.float32)
    im.pixels.foreach_get(px)
    return px.reshape(h, w, 4)


class Texels:
    """An image's texels for the LO scene block, read when the block is written (ao_bake_native.lo_scene_block calls
    write with the block's own (h, w, 4) half-float rows), so that one image at a time is in memory: linear RGBA rows
    from the bottom, alpha straight, as Cycles samples it: Blender's float buffer (a 16-bit or float file: scene linear
    already) or its bytes decoded from sRGB; un-premultiplied where Blender premultiplied a float buffer. A file that
    does not load: magenta, as Cycles. An image the export loaded is freed again in Blender (a 16-bit image's float
    buffer is 16 bytes a texel), so the images are not all held at once (LO baker journal Session 10). Its note, if
    any, goes into notes when written."""

    def __init__(self, im, notes):
        self.im, self.notes = im, notes
        self.loaded = im.has_data  # before im.size, which loads the whole image
        w, h = _png_size(im) or tuple(im.size)
        if not self.loaded and im.has_data:
            im.buffers_free()
        self.magenta = w == 0 or h == 0
        if self.magenta:
            notes.append(f'{im.name} not loaded ({im.filepath}): magenta')
            w = h = 1
        self.width, self.height = int(w), int(h)
        self.nbytes = self.width * self.height * 8

    def write(self, out):
        if self.magenta:
            out[:] = MAGENTA
            return
        im, w, h = self.im, self.width, self.height
        loaded = self.loaded
        try:
            srgb = unpremul = False
            got = tuple(im.size)  # loads it
            if got == (0, 0):  # the header read, the file does not load: magenta, as Cycles
                self.notes.append(f'{im.name} not loaded ({im.filepath}): magenta')
                out[:] = MAGENTA
                return
            if got != (w, h):  # a PNG's header said otherwise: the job falls back to Cycles
                raise RuntimeError(f'{im.name}: {got} loaded, {w} x {h} in its file header')
            px = _pixels(im, w, h)  # first: is_float is known once the image is loaded
            if not im.is_float:
                cs = im.colorspace_settings.name
                if cs == 'sRGB':
                    srgb = True
                elif cs not in ('Non-Color', 'Linear Rec.709', 'Raw'):
                    self.notes.append(f'{im.name}: colour space {cs} read as linear')
            elif im.alpha_mode in ('STRAIGHT', 'PREMUL'):
                # what Blender did to the colour: the same file read as Channel Packed (untouched); the second
                # Blender's file is a snapshot, so the image's mode set back does not reach the artist's file
                mode = im.alpha_mode
                del px
                im.alpha_mode = 'CHANNEL_PACKED'
                im.reload()
                px = _pixels(im, w, h)
                im.alpha_mode = mode
                im.reload()
                unpremul = mode == 'PREMUL'
            for r0 in range(0, h, CHUNK_ROWS):
                c = px[r0:r0 + CHUNK_ROWS]
                o = out[r0:r0 + CHUNK_ROWS]
                if srgb:
                    o[..., :3] = _srgb_rows(c[..., :3])
                    o[..., 3] = c[..., 3]
                elif unpremul:
                    a = c[..., 3:4]
                    o[..., :3] = np.where(a > 0, c[..., :3] / np.maximum(a, 1e-30), 0.0)
                    o[..., 3] = c[..., 3]
                else:
                    o[...] = c
            del px
        finally:
            if not loaded:
                im.buffers_free()


class Program:
    """The materials' programs: one float stream of (op, argument) pairs, an argument only where the op takes one."""

    def __init__(self):
        self.code = []

    def emit(self, e):
        c = self.code
        if is_num(e):
            c += [OP_CONST, float(e)]
            return
        op = e[0]
        if op == 'uv':
            c += [OP_UV, float(e[1] * 2 + e[2])]
            return
        if op == 'attr':
            c += [OP_ATTR, float(e[1] * 4 + e[2])]
            return
        if op == 'img':
            self.emit(e[2])
            self.emit(e[3])
            c += [OP_IMAGE, float(e[1] * 4 + e[4])]
            return
        for x in e[1:]:
            self.emit(x)
        c.append(dict(add=OP_ADD, sub=OP_SUB, mul=OP_MUL, div=OP_DIV, sqrt=OP_SQRT, gt=OP_GT, lt=OP_LT, cmp=OP_CMP,
                      clamp=OP_CLAMP, min=OP_MIN, max=OP_MAX, pow=OP_POW, smooth=OP_SMOOTH)[op])

    def add(self, exprs):
        """The offset of a program leaving the expressions on the stack, in order."""
        at = len(self.code)
        for e in exprs:
            self.emit(e)
        self.code.append(OP_END)
        return at

    def array(self):
        return np.array(self.code, np.float32)


def depth(e):
    """The stack depth an expression needs."""
    if is_num(e) or e[0] in ('uv', 'attr'):
        return 1
    if e[0] == 'img':
        return max(depth(e[2]), 1 + depth(e[3]))
    return max(i + depth(x) for i, x in enumerate(e[1:]))


# ---------------------------------------------------------------------------------------------------------------------
# The LO scene and a master's target
# ---------------------------------------------------------------------------------------------------------------------

def _corner_data(recs, ev):
    """Per triangle (in the scene's order) the corners of every UV map and colour attribute the programs read."""
    n = sum(r['k'] for r in recs)
    K, A = len(ev.uvmaps), len(ev.attrs)
    uvs = np.zeros((n, K, 3, 2), np.float32)
    attrs = np.full((n, A, 3, 4), MISSING_ATTR, np.float32)
    at = 0
    for r in recs:
        me, loops, verts, k = r['mesh'], r['loops'], r['verts'], r['k']
        if r['portal'] or not k:
            at += k
            continue
        for j, name in enumerate(ev.uvmaps):
            layer = me.uv_layers.get(name) if name else next((x for x in me.uv_layers if x.active_render), None)
            if layer is None:
                continue
            a_ = np.empty(len(me.loops) * 2, np.float32)
            layer.uv.foreach_get('vector', a_)
            uvs[at:at + k, j] = a_.reshape(-1, 2)[loops]
        for j, name in enumerate(ev.attrs):
            ca = me.color_attributes
            if name:
                attr = ca.get(name)
            else:
                idx = ca.render_color_index
                attr = ca[idx] if 0 <= idx < len(ca) else None
            if attr is None or attr.domain not in ('POINT', 'CORNER'):
                continue
            a_ = np.empty(len(attr.data) * 4, np.float32)
            attr.data.foreach_get('color', a_)  # scene linear for byte and float colours alike
            a_ = a_.reshape(-1, 4)
            attrs[at:at + k, j] = a_[verts] if attr.domain == 'POINT' else a_[loops]
        at += k
    return uvs, attrs


def scene_args(R, lo, core):
    """The job's LO scene (lo.S, built by lo.lo_scene) as Baker.load_lo's arguments. Returns (args, index: object
    name -> scene object, info: counts and notes for the log)."""
    t0 = time.time()
    S = lo.S
    st = lo.lo_set()
    grey = float(st['grey'])
    share = float(st.get('passthrough', 0.0))
    dg = bpy.context.evaluated_depsgraph_get()
    ev = Evaluator()
    prog = Program()
    cache, entries = {}, []
    defaults, fallback = {}, set()

    def material_entry(col, alpha):
        for e in col + [alpha]:
            if depth(e) > PROGRAM_STACK:
                raise Unknown(f'an expression deeper than {PROGRAM_STACK}')
        if share > 0.0:  # light-occlusion journal decision 60: the alpha times 1 - the share
            alpha = fold('mul', alpha, 1.0 - share)
        code = (tuple(map(repr, col)), repr(alpha))
        if code not in cache:
            cache[code] = len(entries)
            entries.append((prog.add([alpha]), prog.add(col)))
        return cache[code]

    names = sorted(S['static'])
    index = {}
    objects, P, TR, N, FL, TM, recs = [], [], [], [], [], [], []
    nv = nt = 0
    for name in names:
        t = S['static'][name]
        o = bpy.data.objects.get(name)
        if o is None:
            raise RuntimeError(f'{name}: not in the file')
        e = core.evaluated_triangles(o, dg)
        k = len(e['tris'])
        me = t.data
        me.calc_loop_triangles()
        vt = np.empty(len(me.loop_triangles) * 3, np.int64)
        me.loop_triangles.foreach_get('vertices', vt)
        if len(me.loop_triangles) != k or not np.array_equal(vt.reshape(-1, 3), e['tris']):
            raise RuntimeError(f'{name}: the LO scene\'s mesh differs from its evaluated triangles')
        lp = np.empty(k * 3, np.int64)
        me.loop_triangles.foreach_get('loops', lp)
        portal, decal = name in S['portals'], name in S['decals']
        index[name] = len(objects)
        objects.append((nv, len(e['co']), nt, k))
        P.append(e['co'].astype(np.float32))
        TR.append(e['tris'].astype(np.uint32))
        N.append(e['cn'].astype(np.float32).reshape(k, 9))
        FL.append(np.full(k, (1 if portal else 0) | (2 if decal else 0), np.uint32))
        f = np.full(k, 0xFFFFFFFF, np.uint32)
        if not portal and k:
            ev.obj = t
            slots = [s.material for s in o.material_slots] or [None]
            for mi in np.unique(e['mat']).tolist():
                mat = slots[min(int(mi), len(slots) - 1)]
                got = surface(R, mat, ev)
                if got is None:  # lo_material's grey surface
                    if mat is not None:
                        fallback.add(mat.name)
                    idx = material_entry([grey] * 3, 1.0)
                else:
                    col, alpha, why = got
                    try:
                        idx = material_entry(col, alpha)
                    except Unknown as exc:
                        col, alpha, why = [float(x) for x in R.principled_of(mat)[0].inputs['Base Color']
                                           .default_value][:3], 1.0, str(exc)
                        idx = material_entry(col, alpha)
                    if why:
                        defaults[mat.name] = why
                f[e['mat'] == mi] = idx
        TM.append(f)
        recs.append(dict(mesh=me, k=k, loops=lp.reshape(k, 3), verts=e['tris'], portal=portal))
        nv += len(e['co'])
        nt += k
    tc = time.time()
    uvs, attrs = _corner_data(recs, ev)
    images, notes, image_bytes = [], [], 0
    for _name, (_i, im, interp, ext) in sorted(ev.images.items(), key=lambda x: x[1][0]):
        tx = Texels(im, notes)  # read as the block is written (Session 10: one image at a time in memory)
        if interp not in ('Linear', 'Closest'):
            notes.append(f'{im.name}: {interp} sampled as Linear')
        images.append((tx.width, tx.height, EXTENSIONS.get(ext, 0), 1 if interp == 'Closest' else 0, tx))
        image_bytes += tx.nbytes
    args = dict(objects=objects, positions=np.concatenate(P) if P else np.zeros((0, 3), np.float32),
                triangles=np.concatenate(TR) if TR else np.zeros((0, 3), np.uint32),
                normals=np.concatenate(N) if N else np.zeros((0, 9), np.float32),
                flags=np.concatenate(FL) if FL else np.zeros(0, np.uint32),
                tri_mat=np.concatenate(TM) if TM else np.zeros(0, np.uint32), uvs=uvs, attrs=attrs,
                materials=np.array(entries, np.uint32).reshape(-1, 2), program=prog.array(), images=images,
                bounce=st['bounce'], max_bounces=int(st['bounces']), max_transparent=MAX_TRANSPARENT,
                roulette_from=ROULETTE_FROM, grey=grey, loss_scale=float(st.get('loss_scale', 1.0)),
                extrusion=core.EXTRUSION, cast_distance=core.RAY_DISTANCE)
    info = dict(objects=len(objects), triangles=int(nt), materials=len(entries), program=int(len(args['program'])),
                uv_maps=len(ev.uvmaps), attributes=len(ev.attrs), images=len(images), image_bytes=int(image_bytes),
                defaults=defaults, fallback=sorted(fallback), notes=notes, corners_s=round(time.time() - tc, 2),
                seconds=round(time.time() - t0, 2))
    return args, index, info


def target_args(lo, index, item, views, m, posj, tris, cnm, skirt_pos, tri_src, want_rgb, want_y, combine, samples,
                seed, pieces):
    """A master's target as Baker.load_lo_target's arguments: the pieces (core and skirt, each on its source triangle:
    the triangle of the view's source object), the views of views_of with the objects each shows at its frame."""
    S = lo.S
    tri_src = np.asarray(tri_src, np.int64)
    ct = np.asarray(m['core_tris'], np.int64)
    core_p = pieces(tri_src[ct], posj[tris[ct]], cnm[ct], m['muv'][ct])
    ns = len(m['skirt_pos'])
    if ns:
        skirt_p = pieces(tri_src[np.asarray(m['skirt_src'], np.int64)], skirt_pos, m['skirt_n'], m['skirt_uv'])
    else:
        skirt_p = pieces(np.zeros(0, np.int64), np.zeros((0, 3, 3)), np.zeros((0, 3, 3)), np.zeros((0, 3, 2)))
    out = []
    for v in views:
        pl = lo.placements(v['frame'])
        shown = sorted(n for n in v['vis'] if n in index)
        out.append(dict(transform=np.array(v['mat'], dtype=np.float64), copy=int(v['copy']),
                        most_lit=bool(v['most_lit']), samples=int(samples), source=index[v['src']],
                        instances=[(index[n], np.array(pl.get(n, S['base'][n]), dtype=np.float64)) for n in shown]))
    paths = 0 if (want_rgb and want_y) else (1 if want_rgb else 2)  # LO_PATHS_BOTH, _COLOUR, _GREY
    return dict(views=out, core=core_p, skirt=skirt_p, combine=combine or 'AVERAGE', paths=paths, seed=int(seed),
                width=int(m['W']), height=int(m['H']))
