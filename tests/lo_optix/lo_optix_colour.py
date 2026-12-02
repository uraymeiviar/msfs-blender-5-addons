"""The surface colour and alpha of the LO scene's materials for the FSS OptiX LO prototype (journal
20261202.optix-lo-baker.md, Session 3's step 1). Used by lo_optix_input.py (colour=1); runs inside Blender.

What feeds a material's Principled BSDF Base Color (read before the MSFS .Apply AO Group, as ao_bake_lo.lo_material
reads it) and Alpha is evaluated symbolically, channel by channel: constants are folded (an MSFS material's switches
and factors are constants), and what is left is an expression of image samples (an Image Texture's Color or Alpha at a
UV that is a function of a UV map), colour attributes and a few operations. Each material's four expressions (R, G, B
of the colour, the alpha) are compiled into a small stack program the prototype runs at a hit.

A material is then one of:
- constant: no image, no colour attribute;
- image: one image's colour (and alpha) times constants (Session 3's second kind);
- program: anything else the evaluator reduces (colour attributes, two images, the MSFS detail blend); the prototype
  runs it as Cycles would;
- other: a node the evaluator does not know: the Principled BSDF's default colour and alpha, listed.
"""

import math

import numpy as np

REC709 = (0.2126, 0.7152, 0.0722)  # Cycles' colour to float conversion (the scene's luminance)

# the stack program's operations (LoProtoLaunch.h)
OP_CONST, OP_UV, OP_IMAGE, OP_ATTR, OP_ADD, OP_SUB, OP_MUL, OP_DIV, OP_SQRT, OP_GT, OP_LT, OP_CMP, OP_CLAMP, \
    OP_MIN, OP_MAX, OP_POW, OP_SMOOTH, OP_END = range(18)
NAMES = {v: k for k, v in globals().items() if k.startswith('OP_')}


class Unknown(Exception):
    pass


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
        if op == 'smooth':  # smoothstep of a value already in 0 .. 1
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
        self.object_attrs = []  # the object attributes the last evaluation read

    # sockets ------------------------------------------------------------------------------------------------------
    def socket(self, sock, ctx):
        """The value reaching input socket `sock` (inside the group stack ctx), converted to the socket's type."""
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
                if val[0] == val[1] == val[2]:  # a grey: its luminance is itself (the weights add up to 1)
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

    # nodes --------------------------------------------------------------------------------------------------------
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
            return self.vect_math(node, name, ctx), kind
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
            return self.map_range(node, out, ctx), kind
        if t == 'CLAMP':
            if node.clamp_type != 'MINMAX':
                raise Unknown('Clamp RANGE')
            v, lo, hi = (self.socket(node.inputs[k], ctx)[0] for k in ('Value', 'Min', 'Max'))
            return [fold('clamp', v, lo, hi)], 'f'
        if t == 'ATTRIBUTE':
            return self.attribute(node, name), kind
        raise Unknown(f'node {t}')

    def attribute(self, node, name):
        """An Attribute node of type Object: the LO object's custom property or property path (Cycles' lookup), a
        constant per object."""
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
        self.object_attrs.append((an, tuple(vals)))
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
            return [1.0, 0.0, 1.0, 1.0] if name == 'Color' else [1.0]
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

    def vect_math(self, node, name, ctx):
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
        """A colour blend that evaluates only the input a constant factor picks (an MSFS switch's other branch may
        hold nodes the evaluator does not know)."""
        if is_num(f) and f <= 0.0 and bt in ('MIX', 'MULTIPLY', 'ADD'):
            return self.socket(sa, ctx)
        if is_num(f) and f >= 1.0 and bt == 'MIX':
            a = self.socket(sa, ctx)
            return self.socket(sb, ctx)[:3] + [a[3]]
        return self.blend(bt, f, self.socket(sa, ctx), self.socket(sb, ctx))

    def blend(self, bt, f, a, b):
        if bt == 'MIX':
            return [mix(f, x, y) for x, y in zip(a[:3], b[:3])] + [a[3]]
        if bt == 'MULTIPLY':
            return [mix(f, x, fold('mul', x, y)) for x, y in zip(a[:3], b[:3])] + [a[3]]
        if bt == 'ADD':
            return [fold('add', x, fold('mul', f, y)) for x, y in zip(a[:3], b[:3])] + [a[3]]
        raise Unknown(f'blend {bt}')

    def mix_node(self, node, ctx):
        dt = node.data_type
        if dt == 'RGBA':
            ins = [s for s in node.inputs if s.enabled]
            f = self.socket(ins[0], ctx)[0]
            if node.clamp_factor:
                f = fold('clamp', f, 0.0, 1.0)
            r = self.lazy_blend(node.blend_type, f, ins[1], ins[2], ctx)
            if node.clamp_result:
                r = [fold('clamp', x, 0.0, 1.0) for x in r[:3]] + [r[3]]
            return r
        if dt == 'FLOAT':
            ins = [s for s in node.inputs if s.enabled]
            f = self.socket(ins[0], ctx)[0]
            if node.clamp_factor:
                f = fold('clamp', f, 0.0, 1.0)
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

    def map_range(self, node, out, ctx):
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


def through_reroutes(sock):
    while sock is not None and sock.is_linked:
        link = sock.links[0]
        if link.from_node.type == 'REROUTE':
            sock = link.from_node.inputs[0]
            continue
        return link.from_socket
    return None


def surface(R, material, ev):
    """(colour [r, g, b], alpha, kind, why) of an LO surface made from this material, as lo_material reads it; None
    for the fallback grey (no material, no Principled BSDF)."""
    if material is None:
        return None
    p, _out = R.principled_of(material)
    if p is None:
        return None
    sock = p.inputs['Base Color']
    default = [float(x) for x in sock.default_value][:3]
    src = through_reroutes(sock)
    if src is not None and R._is_apply_ao(src.node):
        sock = src.node.inputs[0]  # before the MSFS material multiplies it by the occlusion
    asock = p.inputs['Alpha']
    ev.object_attrs = []
    try:
        col = ev.socket(sock, ())[:3]
        alpha = ev.socket(asock, ())[0]
    except Unknown as e:  # the Principled BSDF's own default values
        return default, float(asock.default_value), 'other', str(e)
    return col, alpha, classify(col, alpha), ''


def srgb_to_linear(x):
    x = np.asarray(x, np.float64)
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def image_texels(im):
    """(width, height, texels (h, w, 4) float32 linear RGBA, rows from the bottom, alpha straight, info) of an image
    as Cycles samples it: Blender's float buffer (a 16-bit or float file: scene linear already) or its bytes decoded
    from sRGB (a byte image in sRGB); un-premultiplied where Blender premultiplied a float buffer (alpha Straight or
    Premultiplied, not Channel Packed)."""
    w, h = im.size
    if w == 0 or h == 0:
        raise Unknown(f'image {im.name} not loaded ({im.filepath})')
    px = np.empty(w * h * 4, np.float32)
    im.pixels.foreach_get(px)
    px = px.reshape(h, w, 4)
    cs = im.colorspace_settings.name
    info = dict(name=im.name, file=im.filepath, size=[w, h], float_buffer=bool(im.is_float), colour_space=cs,
                alpha_mode=im.alpha_mode, depth=int(im.depth))
    if not im.is_float:
        if cs == 'sRGB':
            px[..., :3] = srgb_to_linear(px[..., :3]).astype(np.float32)
        elif cs not in ('Non-Color', 'Linear Rec.709', 'Raw'):
            raise Unknown(f'image {im.name}: colour space {cs}')
    elif im.alpha_mode in ('STRAIGHT', 'PREMUL'):
        # what Blender did to the colour: the same file read as Channel Packed (untouched) against it
        mode = im.alpha_mode
        im.alpha_mode = 'CHANNEL_PACKED'
        im.reload()
        raw = np.empty(w * h * 4, np.float32)
        im.pixels.foreach_get(raw)
        raw = raw.reshape(h, w, 4)
        im.alpha_mode = mode
        im.reload()
        a = raw[..., 3:4]
        info['blender_premultiplied'] = bool(np.allclose(px[..., :3], raw[..., :3] * a, atol=2e-6))
        info['blender_unchanged'] = bool(np.allclose(px, raw, atol=2e-6))
        if mode == 'STRAIGHT':
            px = raw  # the file's straight colour and alpha
        else:  # a premultiplied file: its colour un-premultiplied
            px = raw.copy()
            px[..., :3] = np.where(a > 0, raw[..., :3] / np.maximum(a, 1e-30), 0.0)
    return w, h, px, info


def leaves(e, out):
    if isinstance(e, tuple):
        if e[0] in ('img', 'attr', 'uv'):
            out.add(e[:2] if e[0] != 'img' else ('img', e[1]))
        for x in e[1:]:
            leaves(x, out)
    return out


def classify(col, alpha):
    """constant; image (one image's channels times constants); image x attribute (also times a colour attribute's
    channels: the MSFS base colour times the vertex colour); attribute (a colour attribute times constants); program
    (anything else the evaluator reduces)."""
    ls = set()
    for e in col + [alpha]:
        leaves(e, ls)
    if not ls:
        return 'constant'
    imgs = {x for x in ls if x[0] == 'img'}
    if len(imgs) <= 1 and all(product_of_leaves(e) for e in col + [alpha]):
        has_attr = any(x[0] == 'attr' for x in ls)
        if imgs:
            return 'image x attribute' if has_attr else 'image'
        return 'attribute'
    return 'program'


def product_of_leaves(e):
    """A number, or a product of numbers, image samples and colour attributes."""
    if is_num(e) or e[0] in ('img', 'attr'):
        return True
    if e[0] == 'mul':
        return product_of_leaves(e[1]) and product_of_leaves(e[2])
    return False


# the stack program ---------------------------------------------------------------------------------------------------

class Program:
    """The prototype's per-material programs: one float stream of (op, arguments) per material's four expressions."""

    def __init__(self):
        self.code = []

    def emit_expr(self, e):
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
            self.emit_expr(e[2])
            self.emit_expr(e[3])
            c += [OP_IMAGE, float(e[1] * 4 + e[4])]
            return
        for x in e[1:]:
            self.emit_expr(x)
        c.append(dict(add=OP_ADD, sub=OP_SUB, mul=OP_MUL, div=OP_DIV, sqrt=OP_SQRT, gt=OP_GT, lt=OP_LT, cmp=OP_CMP,
                      clamp=OP_CLAMP, min=OP_MIN, max=OP_MAX, pow=OP_POW, smooth=OP_SMOOTH)[op])

    def add(self, exprs):
        """The offset of a program computing the four expressions (each left on the stack, in order)."""
        at = len(self.code)
        for e in exprs:
            self.emit_expr(e)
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


def show(e):
    if is_num(e):
        return f'{e:.4g}'
    if e[0] == 'img':
        return f'img{e[1]}.{"rgba"[e[4]]}'
    if e[0] in ('uv', 'attr'):
        return f'{e[0]}{e[1]}.{"xyzw"[e[2]] if e[0] == "uv" else "rgba"[e[2]]}'
    return f'{e[0]}(' + ', '.join(show(x) for x in e[1:]) + ')'
