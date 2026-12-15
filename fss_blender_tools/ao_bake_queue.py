"""Bake: the jobs queue (bake-panel redesign journal 20261209.bake-panel-redesign.md, hand-off 2: decisions 1, 8, 9,
13, 29, 40, 41 and 44).

A job is one Enqueue click: its kind (Bake Master: the masters baked in a second Blender, as the bake ran before the
queue; From Master: Apply into the texture sets, in this Blender), the selected objects by name with each mesh's hash
at the click, the active object, the scene frame, and the values it runs with: the Bake's scene settings, the
objects' and their meshes' own bake settings and, for Apply, the texture sets' Apply settings, all as they were at
the click (copies of their stored values, put in place while the job plans and writes its snapshot, and for Apply
while each of its steps runs, then the panel's values back). The queue lives in memory: gone when a file opens or
Blender quits.

Run takes the first pending job, runs it, then the next, in the order of the clicks; jobs can be added and pending
ones removed meanwhile. A failure stops the queue (decision 41): an object renamed or deleted, a mesh whose hash
differs from its click's, a bake that failed: the job is Failed with the reason on the object's row, the jobs after it
stay pending, Run continues with the first pending job. Cancel stops the running job after its current tile (the
object keeps its old master) and the queue; the pending jobs stay. Pause (decision 40): a bake job's runner stops after
the current tile and keeps the master's tiles (ao_bake_runner.TileStore), the second Blender and FSS OptiX quit;
Resume writes a new snapshot and starts a new second Blender on the items not finished, the paused master continuing
at its next tile when its mesh, surroundings and settings are unchanged; an Apply job pauses between texture sets.

The engine is tick(): Blender's timer calls it while the queue runs (a background Blender runs no timer: run(wait=True)
and the tests call it in a loop).
"""
import contextlib
import json
import time

import bpy

from . import ao_bake_apply as apply_mod
from . import ao_bake_core as core
from . import ao_bake_preview as preview
from . import ao_bake_store as store

BAKE, APPLY, FETCH = 'BAKE', 'APPLY', 'FETCH'  # FETCH: From Master into a vertex colour (hand-off 3a)
PENDING, RUNNING, PAUSED, DONE, FAILED, CANCELLED = 'PENDING', 'RUNNING', 'PAUSED', 'DONE', 'FAILED', 'CANCELLED'
STATE_ICONS = {PENDING: 'TIME', RUNNING: 'PLAY', PAUSED: 'PAUSE', DONE: 'CHECKMARK', FAILED: 'ERROR',
               CANCELLED: 'CANCEL'}
TICK_S = 0.2  # the queue's timer
MESH_CHANGED = 'mesh changed since enqueued'
GONE = 'renamed or deleted since enqueued'

# the queue: its jobs in click order; state IDLE (stopped or never run), RUNNING, PAUSED; seg: the running job's
# current run (a bake in the second Blender or Apply's steps), None between jobs
Q = dict(jobs=[], next_id=1, state='IDLE', seg=None, pause=False, cancel=False, wait=False, t_run=None)


def reset():
    """The queue emptied (a file opened: decision 29). A bake of the queue still running ends as a bake started
    without the queue (ao_bake._poll_timer finishes it); an Apply of the queue is closed."""
    seg = Q['seg']
    if seg is not None and seg.get('gen') is not None:
        try:
            seg['gen'].close()
        except Exception:  # noqa: BLE001
            pass
        from . import ao_bake
        ao_bake._apply_run.update(gen=None, cancel=False)
    if seg is not None and seg['kind'] == BAKE and store.running() and not bpy.app.background:
        from . import ao_bake
        if not bpy.app.timers.is_registered(ao_bake._poll_timer):
            bpy.app.timers.register(ao_bake._poll_timer, first_interval=0.5)
    if bpy.app.timers.is_registered(_timer):
        bpy.app.timers.unregister(_timer)
    Q.update(jobs=[], state='IDLE', seg=None, pause=False, cancel=False, wait=False, t_run=None)


def active():
    """The queue runs a job or is paused (the panel then lets the artist enqueue beside it)."""
    return Q['state'] in ('RUNNING', 'PAUSED')


def job_of(job_id):
    return next((j for j in Q['jobs'] if j['id'] == job_id), None)


def current():
    return next((j for j in Q['jobs'] if j['state'] in (RUNNING, PAUSED)), None)


def pending():
    return [j for j in Q['jobs'] if j['state'] == PENDING]


def blocked():
    """A failed job before the first pending one: Run continues after it (decision 41), Enqueue does not start."""
    return any(j['state'] == FAILED for j in Q['jobs'])


# ---------------------------------------------------------------------------------------------------------------------
# A job's values: copies of the stored settings at the click
# ---------------------------------------------------------------------------------------------------------------------

def _id_of(key):
    kind, name, _prop = key
    coll = {'SCENE': bpy.data.scenes, 'OBJECT': bpy.data.objects, 'MESH': bpy.data.meshes,
            'MATERIAL': bpy.data.materials}[kind]
    return coll.get(name)


def _read(idb, prop):
    """A registered property group's stored values (Blender keeps a group's values, and the custom keys its getters
    and setters write, as ID properties; a value never set is not stored and reads as its default)."""
    sp = idb.bl_system_properties_get()
    g = sp.get(prop) if sp is not None else None
    return g.to_dict() if g is not None else {}


def _write(idb, prop, values):
    """The stored values replaced, without the properties' update functions (nothing is redrawn or recomputed)."""
    if idb.library is not None:
        return
    sp = idb.bl_system_properties_get(do_create=True)
    g = sp.get(prop)
    if g is None:
        if values:
            sp[prop] = values
        return
    g.clear()
    if values:
        g.update(values)


def capture(context, objects, materials=()):
    """{(kind, name, group): values} of the scene's Bake settings, the objects' and their meshes' bake settings and
    the materials' Apply settings, as stored now."""
    keys = [('SCENE', context.scene.name, 'fss_ao_bake')]
    for o in objects:
        keys.append(('OBJECT', o.name, 'fss_ao_bake'))
        if o.type == 'MESH' and o.data is not None:
            keys.append(('MESH', o.data.name, 'fss_ao_shared'))
    keys += [('MATERIAL', m.name, 'fss_ao_apply') for m in materials]
    out = {}
    for key in dict.fromkeys(keys):
        idb = _id_of(key)
        if idb is not None:
            out[key] = _read(idb, key[2])
    return out


def _swap(values):
    prev = {}
    for key, v in values.items():
        idb = _id_of(key)
        if idb is None or idb.library is not None:
            continue
        prev[key] = _read(idb, key[2])
        _write(idb, key[2], v)
    return prev


@contextlib.contextmanager
def job_values(job):
    """The job's values in place of the panel's, back when the block ends; with the scene's unit scale of the click
    (hand-off 1: a master's layout in px/cm reads it)."""
    prev = _swap(job['values'])
    units = bpy.context.scene.unit_settings
    scale0, scale = units.scale_length, job.get('unit_scale', units.scale_length)
    if scale != scale0:
        units.scale_length = scale
    try:
        yield
    finally:
        _swap(prev)
        if scale != scale0:
            units.scale_length = scale0


@contextlib.contextmanager
def job_frame(job):
    """The scene at the job's frame (the frame of its click) while the block runs."""
    scene = bpy.context.scene
    f0, s0 = scene.frame_current, scene.frame_subframe
    f, sf = job['frame']
    moved = (f, sf) != (f0, s0)
    if moved:
        scene.frame_set(int(f), subframe=float(sf))
    try:
        yield
    finally:
        if moved:
            scene.frame_set(f0, subframe=s0)


def job_objects(job):
    """(objects found by name, names not found)."""
    found, gone = [], []
    for row in job['objects']:
        o = bpy.data.objects.get(row['name'])
        (found if o is not None else gone).append(o if o is not None else row['name'])
    return found, gone


@contextlib.contextmanager
def job_selection(job, objs):
    """The context of the click: its objects selected, its active object active."""
    active = bpy.data.objects.get(job['active'] or '')
    if active not in objs:
        active = objs[0] if objs else None
    with bpy.context.temp_override(selected_objects=objs, active_object=active, object=active):
        yield bpy.context


def mesh_hash(obj, depsgraph):
    """Decision 8: what tells a mesh changed since the click (the evaluated triangles, as Refresh hashes them), and
    its marked seams (hand-off 1: the master's layout cuts its islands at them)."""
    if obj.type != 'MESH':
        return None
    ev = core.evaluated_triangles(obj, depsgraph)
    return core.mesh_hash(ev) + ':' + core.seam_hash(core.tri_seams(ev))


# ---------------------------------------------------------------------------------------------------------------------
# Enqueue
# ---------------------------------------------------------------------------------------------------------------------

def _layers(s, kind):
    from . import ao_bake
    if kind == BAKE:
        names = (['AO'] if s.bake_ao else []) + (['CM'] if s.curvature and s.run_kind != 'BLEND' else [])
        if s.run_kind != 'BLEND':
            names += [core.CHANNEL_NAMES[g] for g in ao_bake.bake_groups(s)]
        names += [core.LO_NAMES[g] for g in store.lo_layers_wanted(s)]
        return names
    return ((['AO'] if s.apply_ao else []) + (['CM'] if s.apply_cm else [])
            + [core.CHANNEL_NAMES[g] for g in ao_bake.apply_groups(s)])


def _stored_number(s, prop, value):
    """What Blender stores for a setting's value (an enum's number, a bool as 0 or 1, a number as it is)."""
    rna = s.bl_rna.properties[prop]
    if rna.type == 'ENUM':
        return rna.enum_items[value].value
    if rna.type == 'BOOLEAN':
        return int(bool(value))
    return value


def override_values(values, context, overrides):
    """Bake-panel redesign hand-off 3a, step 6: the job's own choices of the scene's ticks (which layer it bakes,
    Replace or Blend, the vertex colour modes) put into its captured Default Settings, so the job plans as the old
    Run did with those ticks and nothing else changes."""
    key = ('SCENE', context.scene.name, 'fss_ao_bake')
    s = context.scene.fss_ao_bake
    vals = dict(values.get(key) or {})
    for prop, value in (overrides or {}).items():
        vals[prop] = _stored_number(s, prop, value)
    values[key] = vals
    return values


def enqueue(context, kind, opts=None, overrides=None, title=None, what=None):
    """A job of the selected objects (decision 8), added at the end of the queue. opts: the tests' options (hidden,
    test_tile_delay, tile, test_delay). Hand-off 3a: overrides, the job's own ticks (override_values); title, its name
    in the queue ('AO Bake Master'); what, a Fetch job's master (ALBEDO, ORM, EMIS)."""
    s = context.scene.fss_ao_bake
    objs = sorted(context.selected_objects, key=lambda o: o.name)
    dg = context.evaluated_depsgraph_get()
    mats = []
    if kind == APPLY:
        mats = list(dict.fromkeys(sl.material for o in objs for sl in getattr(o, 'material_slots', ())
                                  if sl.material is not None))
    active = context.view_layer.objects.active
    values = capture(context, objs, mats)
    if overrides:
        override_values(values, context, overrides)
    run_kind = (overrides or {}).get('run_kind', s.run_kind)
    blend = kind == BAKE and run_kind == 'BLEND'
    to_blend = kind == BAKE and bool((overrides or {}).get('to_blend'))  # hand-off 3b: To Master's Blend with Master
    layers = _layers(s, kind) if overrides is None else []
    job = dict(id=Q['next_id'], kind=kind, blend=blend, to_blend=to_blend, layers=layers, title=title, what=what,
               objects=[dict(name=o.name, hash=mesh_hash(o, dg), result='', reason='') for o in objs],
               active=active.name if active is not None else '', frame=(context.scene.frame_current,
                                                                        context.scene.frame_subframe),
               values=values, unit_scale=context.scene.unit_settings.scale_length,
               state=PENDING, opts=dict(opts or {}), open=False,
               plan=None, finished=[], n_items=0, results=[], reports=[], lines=[], spent=0.0, progress=0.0,
               segments=0, done_units=0, apply_sets=None, created=time.time())
    Q['next_id'] += 1
    Q['jobs'].append(job)
    return job


def label(job):
    n = len(job['objects'])
    objects = f"[{n} Object{'s' if n != 1 else ''}]"
    if job.get('title'):  # hand-off 3a: the layer and the tab it was enqueued from
        return f"{job['title']}{' (Blend)' if job['blend'] or job.get('to_blend') else ''} {objects}"
    what = ('Blend Bake' if job['blend'] else 'Bake Master') if job['kind'] == BAKE else 'From Master'
    layers = ', '.join(job['layers'])
    return f"{what} {layers} {objects}".replace('  ', ' ')


# ---------------------------------------------------------------------------------------------------------------------
# Run, Pause, Resume, Cancel
# ---------------------------------------------------------------------------------------------------------------------

def run(wait=False):
    """Run or Resume: the queue from its first pending (or its paused) job. wait: until it stops (scripts, tests)."""
    if Q['state'] == 'RUNNING':
        return
    Q.update(state='RUNNING', pause=False, cancel=False, wait=bool(wait), t_run=time.time())
    if wait:
        while True:
            delay = tick()
            if delay is None:
                break
            if store.running():
                time.sleep(min(delay, 0.2))
        return
    if not bpy.app.timers.is_registered(_timer):
        bpy.app.timers.register(_timer, first_interval=0.05)


def _timer():
    try:
        delay = tick()
    except Exception:  # noqa: BLE001 -- the queue stops rather than the timer dying silently
        import traceback
        traceback.print_exc()
        delay = None
        Q['state'] = 'IDLE'
    _redraw()
    return delay


def _redraw():
    from . import ao_bake
    ao_bake._redraw(sidebar_only=True)


def pause():
    """Decision 40: the running job stops after its current tile (a bake) or texture set (Apply)."""
    if Q['state'] != 'RUNNING':
        return
    Q['pause'] = True
    seg = Q['seg']
    if seg is not None and seg['kind'] == BAKE and store.running():
        store.pause()
    elif seg is None:  # between jobs
        Q['state'] = 'PAUSED'


def cancel():
    """Cancel: the running job stopped after its current tile (its object keeps its old master), the queue stopped;
    a paused job cancelled (its kept tiles removed). The pending jobs stay."""
    if Q['state'] == 'PAUSED':
        job = current()
        if job is not None:
            job['state'] = CANCELLED
            job['lines'].append('cancelled while paused')
        store.drop_paused()
        Q.update(state='IDLE', pause=False, cancel=False)
        return
    if Q['state'] != 'RUNNING':
        return
    Q['cancel'] = True
    seg = Q['seg']
    if seg is not None and seg['kind'] == BAKE and store.running():
        store.cancel()


def remove(job_id, name=None):
    """X: a job not running (or one object of a pending job) removed from the queue."""
    job = job_of(job_id)
    if job is None or job['state'] == RUNNING:  # decision 77: a finished job too
        return False
    if name is not None:
        if job['state'] != PENDING:
            return False
        job['objects'] = [r for r in job['objects'] if r['name'] != name]
        if job['objects']:
            return True
    if job['state'] == PAUSED:
        store.drop_paused()
        Q.update(state='IDLE', pause=False)
    Q['jobs'].remove(job)
    return True


def clear():
    """Clear: every job but the running one."""
    if any(j['state'] == PAUSED for j in Q['jobs']):
        store.drop_paused()
        if Q['state'] == 'PAUSED':
            Q.update(state='IDLE', pause=False)
    Q['jobs'] = [j for j in Q['jobs'] if j['state'] == RUNNING]


# ---------------------------------------------------------------------------------------------------------------------
# The engine
# ---------------------------------------------------------------------------------------------------------------------

def tick():
    """One step of the queue; the seconds to the next, or None when it stopped (done, failed, cancelled, paused)."""
    if Q['state'] != 'RUNNING':
        return None
    seg = Q['seg']
    if seg is None:
        if Q['cancel']:
            Q.update(state='IDLE', cancel=False, pause=False)
            return None
        if Q['pause']:
            Q.update(state='PAUSED', pause=False)
            return None
        from . import ao_bake
        if store.running() or ao_bake._apply_run['gen'] is not None:
            return 0.5  # a bake or Apply not of the queue: after it
        job = next((j for j in Q['jobs'] if j['state'] in (PAUSED, PENDING)), None)
        if job is None:
            Q['state'] = 'IDLE'
            return None
        try:
            _start(job)
        except Exception as exc:  # noqa: BLE001 -- the job failed, the queue stops (decision 41)
            import traceback
            traceback.print_exc()
            gen = (Q['seg'] or {}).get('gen')
            if gen is not None:
                gen.close()
            _fail(job, [f'{type(exc).__name__}: {exc}'])
        return 0.05 if Q['state'] == 'RUNNING' else None
    if seg['kind'] == BAKE:
        return _bake_tick(seg)
    return _apply_tick(seg)


def _fail(job, lines, rows=None):
    job['state'] = FAILED
    job['lines'] += lines
    for row in job['objects']:
        if rows and row['name'] in rows:
            row['result'], row['reason'] = 'failed', rows[row['name']]
    for line in lines:
        print('AO Queue:', f'{label(job)}: {line}')
    Q.update(seg=None, state='IDLE', pause=False, cancel=False)


def _checks(job, objs, gone):
    """Decision 41 at a job's start: its objects found by name, their meshes as at the click (not on Resume: a mesh
    edited during a pause bakes that object again from its first tile). {name: reason} of the failed ones."""
    rows = {n: GONE for n in gone}
    if job['segments'] == 0:
        dg = bpy.context.evaluated_depsgraph_get()
        want = {r['name']: r['hash'] for r in job['objects']}
        for o in objs:
            if want.get(o.name) is not None and mesh_hash(o, dg) != want[o.name]:
                rows[o.name] = MESH_CHANGED
    return rows


def _start(job):
    """The job's first run, or the run that resumes it."""
    resume = job['state'] == PAUSED
    job['state'] = RUNNING
    job['t_seg'] = time.time()
    objs, gone = job_objects(job)
    if not objs and not gone:
        job['state'] = DONE
        return
    if job['kind'] == BAKE:
        _start_bake(job, objs, gone, resume)
    elif job['kind'] == FETCH:
        _run_fetch(job, objs, gone)
    else:
        _start_apply(job, objs, gone)


class _Shim:
    """The bake operator's own values for its _plan and _launch, the reports kept on the job."""

    def __init__(self, job, **kw):
        self.job = job
        self.levels = []
        o = job['opts']
        self.scope, self.hidden, self.wait = 'AUTO', bool(o.get('hidden')), False
        self.test_delay, self.tile = float(o.get('test_delay', 0.0)), int(o.get('tile', 0))
        self.test_tile_delay = float(o.get('test_tile_delay', 0.0))
        self.then_apply, self.blend, self.own_timer, self.resume = False, job['blend'], False, False
        self.__dict__.update(kw)

    def report(self, level, msg):
        self.levels.append(set(level))
        self.job['lines'].append(msg)


def _restricted(plan, finished):
    """Decision 40: the first run's plan without the items a run before finished ((key, layer) pairs)."""
    done_ao = {k for k, layer in finished if layer != 'LO'}
    done_lo = {k for k, layer in finished if layer == 'LO'}
    out = dict(what={k: v for k, v in plan['what'].items() if k not in done_ao},
               channels={k: v for k, v in plan['channels'].items() if k not in done_ao},
               lo={k: v for k, v in plan['lo'].items() if k not in done_lo})
    if plan.get('mix') is not None:
        left = set(out['what']) | set(out['lo'])
        out['mix'] = {k: v for k, v in plan['mix'].items() if k in left}
    return out


def _start_bake(job, objs, gone, resume):
    from . import ao_bake
    with job_frame(job), job_values(job):
        rows = _checks(job, objs, gone)
        if rows:
            _fail(job, [f'{n}: {why}' for n, why in sorted(rows.items())], rows)
            return
        if not resume:
            store.drop_paused()  # a paused master of a job removed or cancelled
        with job_selection(job, objs) as ctx:
            shim = _Shim(job, resume=resume)
            op = ao_bake.FSS_OT_AOBakeStart
            plan = op._plan_blend(shim, ctx) if job['blend'] else op._plan(shim, ctx)
            if job['plan'] is None:
                if isinstance(plan, set):  # nothing to bake (decision 75: Run then applies); a Blend Run refused
                    if job['blend']:
                        _fail(job, [] if job['lines'] else ['nothing to blend'])
                        return
                    job['state'] = DONE
                    for row in job['objects']:
                        row['result'] = row['result'] or 'nothing to bake'
                    _end_job(job)
                    return
                job['plan'] = dict(what=dict(plan['what']), channels=dict(plan['channels']), lo=dict(plan['lo']),
                                   mix=plan.get('mix'))
                job['n_items'] = len(plan['what']) + len(plan['lo'])
                job['stems'] = {o.name: store.items_for_objects([o]) for o in objs}
            else:
                if isinstance(plan, set) and job['blend']:
                    _fail(job, ['nothing to blend on Resume'])
                    return
                p = _restricted(job['plan'], {tuple(x) for x in job['finished']})
                if job['blend'] and isinstance(plan, dict):
                    p['mix'] = {k: v for k, v in (plan.get('mix') or {}).items() if k in p['mix']}
                plan = p
            got = op._launch(shim, ctx, plan)
    if got != {'FINISHED'}:
        _fail(job, ['the bake did not start'])
        return
    job['segments'] += 1
    try:
        with open(store._run['job'], encoding='utf-8') as f:
            items = [(it['key'], it.get('layer') or '') for it in json.load(f).get('items') or ()]
    except (OSError, ValueError, TypeError, KeyError):
        items = []
    Q['seg'] = dict(kind=BAKE, job=job['id'], phase='baking', items=items, status=None, t0=time.time())
    if Q['pause']:  # Pause pressed before the bake started
        store.pause()
    if Q['cancel']:
        store.cancel()


def _bake_tick(seg):
    from . import ao_bake
    if seg['phase'] == 'baking':
        if store.running():
            if Q['wait']:
                store._run['proc'].wait()
            else:
                ao_bake.read_progress()  # ao_bake._poll_timer is not registered for a job of the queue
                _job_progress(seg)
                return TICK_S
        seg['phase'] = 'finishing'
        ao_bake.finish_bake()  # done() calls bake_ended (at once, or after the Preview's copies)
    if seg['phase'] != 'ended':
        return TICK_S
    _end_bake(seg)
    return 0.05 if Q['state'] == 'RUNNING' else None


def _job_progress(seg):
    job = job_of(seg['job'])
    if job is None:
        return
    from . import ao_bake
    st = ao_bake._state()
    n = max(job['n_items'], 1)
    seg_n = max(len(seg['items']), 1)
    f = max(st.progress, st.n_done / max(st.n_total, 1))
    job['progress'] = min(1.0, (len(job['finished']) + f * seg_n) / n)


def bake_ended(status):
    """ao_bake.finish_bake's last step (done): a bake of the queue ended."""
    seg = Q['seg']
    if seg is None or seg['kind'] != BAKE or seg['phase'] not in ('baking', 'finishing'):
        return
    seg.update(phase='ended', status=status)
    if Q['wait'] or bpy.app.background:
        return
    if not bpy.app.timers.is_registered(_timer) and Q['state'] == 'RUNNING':
        bpy.app.timers.register(_timer, first_interval=0.05)


def _rows_of(job, by_key):
    """Each object's result from its masters' results ({key: [results]})."""
    stems = job.get('stems') or {}
    for row in job['objects']:
        rs = [r for k in stems.get(row['name'], ()) for r in by_key.get(k, ())]
        if not rs:
            continue
        bad = [r for r in rs if r['status'] == 'failed']
        if bad:
            row['result'], row['reason'] = 'failed', bad[0].get('reason', '')
        elif any(r['status'] == 'skipped' for r in rs):
            row['result'] = 'skipped'
            row['reason'] = next(r.get('reason', '') for r in rs if r['status'] == 'skipped')
        elif any(r['status'] in ('cancelled', 'paused') for r in rs):
            row['result'] = next(r['status'] for r in rs if r['status'] in ('cancelled', 'paused'))
            row['reason'] = next(r.get('reason', '') for r in rs if r['status'] in ('cancelled', 'paused'))
        elif all(r['status'] in ('baked', 'updated') for r in rs):
            row['result'], row['reason'] = 'baked', ''


def _end_bake(seg):
    job = job_of(seg['job'])
    Q['seg'] = None
    status = seg['status'] or {}
    if job is None:
        return
    job['spent'] += time.time() - job['t_seg']
    results = status.get('results') or []
    by_key = {}
    for idx, r in enumerate(results):
        by_key.setdefault(r.get('key'), []).append(r)
        if r.get('status') not in ('paused', 'cancelled') and idx < len(seg['items']):
            job['finished'].append(seg['items'][idx])
            job['results'].append(r)
    _rows_of(job, by_key)
    failed = [r for r in results if r.get('status') == 'failed']
    state = status.get('state')
    if status and status.get('reason'):
        job['lines'].append(status['reason'])
    if failed or state == 'failed' or not status:
        _fail(job, [f"{r.get('name')}: {r.get('reason', '')}" for r in failed]
              or ([] if status else ['the bake ended without a status']))
        return
    if state == 'paused':
        job['state'] = PAUSED
        r = next((r for r in results if r.get('status') == 'paused'), None)
        job['where'] = f"{r['name']}: {r.get('reason', '')}" if r else 'between objects'
        Q.update(state='PAUSED', pause=False)
        return
    if state == 'cancelled' or Q['cancel']:
        job['state'] = CANCELLED
        job['lines'].append('cancelled')
        Q.update(state='IDLE', cancel=False, pause=False)
        return
    job['state'] = DONE
    job['progress'] = 1.0
    _end_job(job)


def _end_job(job):
    job['t_end'] = time.time()
    print('AO Queue:', f"{label(job)}: {job['state'].lower()} in {job['spent']:.1f} s")
    if Q['cancel']:
        Q.update(state='IDLE', cancel=False, pause=False)
    elif Q['pause']:
        Q.update(state='PAUSED', pause=False)


# ---------------------------------------------------------------------------------------------------------------------
# From Master into a vertex colour (Fetch) in this Blender (hand-off 3a, step 6)
# ---------------------------------------------------------------------------------------------------------------------

def _run_fetch(job, objs, gone):
    """Decision 93's Fetch as a job: the objects' masters into the colour attribute each one's Read names, at once."""
    from . import ao_bake
    with job_frame(job), job_values(job):
        rows = _checks(job, objs, gone)
        if rows:
            _fail(job, [f'{n}: {why}' for n, why in sorted(rows.items())], rows)
            return
        with job_selection(job, objs) as ctx:
            if store._state['refreshed'] is None or any(o.name not in store._state['by_object'] for o in objs):
                store.refresh(ctx)
                ao_bake.sync_state(ctx)
            why = ao_bake.fetch_problems(ctx).get(job['what'])
            if why:
                _fail(job, [f"Fetch {apply_mod.FETCH_NAMES[job['what']]}: {why}"])
                return
            t = time.time()
            rep = ao_bake.fetch(ctx, list(objs), job['what'])
    job['spent'] += time.time() - t
    job['lines'] += [f"{rep['corners']} corners"] + list(rep['lines'])[:6]
    for row in job['objects']:
        row['result'] = 'fetched'
    job['state'] = DONE if rep['corners'] else FAILED
    job['progress'] = 1.0
    if job['state'] == FAILED:
        _fail(job, ['nothing fetched'])
        return
    _end_job(job)


# ---------------------------------------------------------------------------------------------------------------------
# From Master (Apply) in this Blender
# ---------------------------------------------------------------------------------------------------------------------

APPLY_SLICE_S = 0.1


def _start_apply(job, objs, gone):
    from . import ao_bake
    with job_frame(job), job_values(job):
        rows = _checks(job, objs, gone)
        if rows:
            _fail(job, [f'{n}: {why}' for n, why in sorted(rows.items())], rows)
            return
        with job_selection(job, objs) as ctx:
            if store._state['refreshed'] is None or any(o.name not in store._state['by_object'] for o in objs):
                store.refresh(ctx)
                ao_bake.sync_state(ctx)
            if job['apply_sets'] is None:
                why = ao_bake.apply_problems(ctx)
                if why:
                    _fail(job, why)
                    return
                shim = _Shim(job, scope='SELECTED', material='', faces=False)
                got = ao_bake.FSS_OT_AOApply._materials(shim, ctx)
                if got is None:
                    _fail(job, ['nothing to apply'] if not job['lines'] else [])
                    return
                job['apply_sets'] = [m.name for m in got[0]]
            mats = [bpy.data.materials[n] for n in job['apply_sets'] if n in bpy.data.materials]
            if not mats:
                _fail(job, ['its texture sets are gone'])
                return
            preview.cancel_copy('an Apply started')
            # light-occlusion journal decision 57: a layer baked for an older mesh is skipped (Apply but Skip), named
            # in the report: the queue asks nothing while it runs
            gen = apply_mod.apply_steps(bpy.context, mats, list(objs), outdated='KEEP', faces=None,
                                        skip=job['done_units'])
    job['segments'] += 1
    st = ao_bake._state()
    st.applying, st.apply_set, st.apply_sets, st.apply_factor = True, job['done_units'], len(mats), 0.0
    st.apply_material, st.apply_what, st.apply_elapsed = mats[0].name, 'Starting', 0.0
    ao_bake._apply_run.update(gen=gen, cancel=False, t0=time.time())
    Q['seg'] = dict(kind=APPLY, job=job['id'], gen=gen, unit=job['done_units'], pause_at=None,
                    objs=[o.name for o in objs],
                    t0=time.time())


def _apply_tick(seg):
    from . import ao_bake
    job = job_of(seg['job'])
    st = ao_bake._state()
    gen = seg['gen']
    objs = [o for o in (bpy.data.objects.get(n) for n in seg['objs']) if o is not None]
    t = time.time()
    end = None
    with job_values(job), job_selection(job, objs):
        while end is None and (Q['wait'] or time.time() - t < APPLY_SLICE_S):
            if Q['cancel'] or ao_bake._apply_run['cancel']:
                gen.close()  # the set being applied: its .tmp removed, its file untouched
                end = ('cancel', [])
                break
            try:
                i, n, name, frac, what = next(gen)
            except StopIteration as stop:
                end = ('done', stop.value or [])
                break
            except Exception as exc:  # noqa: BLE001
                gen.close()
                end = ('error', [dict(material=st.apply_material, error=f'stopped by an error: {exc}')])
                break
            if Q['pause'] and seg['pause_at'] is None:
                seg['pause_at'] = i
            if seg['pause_at'] is not None and i > seg['pause_at']:  # decision 40: between texture sets
                gen.close()
                job['done_units'] = i
                end = ('pause', [])
                break
            seg['unit'] = i
            st.apply_set, st.apply_sets, st.apply_material, st.apply_what = i, n, name, what
            st.apply_factor = (i + frac) / max(n, 1)
            job['progress'] = st.apply_factor
    st.apply_elapsed = time.time() - seg['t0']
    if end is None:
        return 0.02
    kind, reports = end
    ao_bake._apply_run.update(gen=None, cancel=False)
    st.applying = False
    Q['seg'] = None
    job['spent'] += time.time() - job['t_seg']
    job['reports'] += reports
    apply_mod.packed_changed()  # bake panel decision 63
    lines = [line for rep in reports for line in apply_mod.report_lines(rep)]
    for line in lines:
        print('AO Apply:', line)
    errors = [line for rep in reports if rep.get('error') for line in apply_mod.report_lines(rep)]
    st.apply_report = '\n'.join(errors)
    if kind == 'pause':
        job['state'] = PAUSED
        job['where'] = f'after texture set {job["done_units"]} of {st.apply_sets}'
        Q.update(state='PAUSED', pause=False)
        return None
    if kind == 'cancel':
        job['state'] = CANCELLED
        job['lines'].append(f'cancelled: {st.apply_set} of {st.apply_sets} texture set(s) written before, '
                            f'{st.apply_material} not written')
        Q.update(state='IDLE', cancel=False, pause=False)
        return None
    job['lines'] += [line for line in lines if line.startswith('  ')][:8]
    for row in job['objects']:
        row['result'] = 'applied'
    if errors:
        _fail(job, errors)
        return None
    job['state'] = DONE
    job['progress'] = 1.0
    _end_job(job)
    return 0.05 if Q['state'] == 'RUNNING' else None


# ---------------------------------------------------------------------------------------------------------------------
# Progress
# ---------------------------------------------------------------------------------------------------------------------

def overall():
    """Decision 29 and 44: (factor, done jobs, pending jobs, spent s, left s or None): each object of each job one
    step, the running job's by its share; the time left from the rate so far."""
    total = done = 0.0
    n_done = n_pending = 0
    spent = 0.0
    for j in Q['jobs']:
        if j['state'] in (FAILED, CANCELLED):
            continue
        k = len(j['objects'])
        total += k
        spent += j['spent']
        if j['state'] == DONE:
            done += k
            n_done += 1
        elif j['state'] in (RUNNING, PAUSED):
            done += k * j['progress']
            n_pending += 1
            if j['state'] == RUNNING and j.get('t_seg'):
                spent += time.time() - j['t_seg']
        else:
            n_pending += 1
    f = done / total if total else 0.0
    left = spent / done * (total - done) if done > 0 else None
    return f, n_done, n_pending, spent, left


# ---------------------------------------------------------------------------------------------------------------------
# Operators and the panel (minimal: hand-off 3 builds the full Jobs Queue panel)
# ---------------------------------------------------------------------------------------------------------------------

class FSS_OT_AOQueueRun(bpy.types.Operator):
    bl_idname = 'fss.ao_queue_run'
    bl_label = 'Run'
    bl_description = ('Run the jobs queue from its first pending job, one job after another in the order they were '
                      'added; a paused queue resumes where it stopped')
    bl_options = {'REGISTER'}

    wait: bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})  # tests: return when stopped

    @classmethod
    def poll(cls, context):
        return Q['state'] == 'PAUSED' or (Q['state'] == 'IDLE' and bool(pending()) and bool(bpy.data.filepath))

    def execute(self, context):
        run(wait=self.wait)
        return {'FINISHED'}


class FSS_OT_AOQueuePause(bpy.types.Operator):
    bl_idname = 'fss.ao_queue_pause'
    bl_label = 'Pause'
    bl_description = ('Pause after the current tile (Apply: after the current texture set): the second Blender and '
                      'FSS OptiX quit and free their memory; Resume continues at the next tile')
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return Q['state'] == 'RUNNING' and not Q['pause']

    def execute(self, context):
        pause()
        return {'FINISHED'}


class FSS_OT_AOQueueCancel(bpy.types.Operator):
    bl_idname = 'fss.ao_queue_cancel'
    bl_label = 'Cancel'
    bl_description = ('Stop the running job after its current tile (its object keeps its old master) and the queue; '
                      'the pending jobs stay')
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return Q['state'] in ('RUNNING', 'PAUSED') and not Q['cancel']

    def execute(self, context):
        cancel()
        return {'FINISHED'}


class FSS_OT_AOQueueClear(bpy.types.Operator):
    bl_idname = 'fss.ao_queue_clear'
    bl_label = 'Clear'
    bl_description = 'Remove every job from the queue: the pending, the finished, the failed and a paused one'
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return Q['state'] != 'RUNNING' and bool(Q['jobs'])

    def execute(self, context):
        clear()
        return {'FINISHED'}


class FSS_OT_AOQueueRemove(bpy.types.Operator):
    bl_idname = 'fss.ao_queue_remove'
    bl_label = 'Remove'
    bl_description = 'Remove this job from the queue (an object: only it from this pending job)'
    bl_options = {'REGISTER', 'INTERNAL'}

    job: bpy.props.IntProperty(options={'SKIP_SAVE'})
    name: bpy.props.StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        return {'FINISHED'} if remove(self.job, self.name or None) else {'CANCELLED'}


class FSS_OT_AOQueueToggle(bpy.types.Operator):
    bl_idname = 'fss.ao_queue_toggle'
    bl_label = 'Show Objects'
    bl_description = "Show or hide this job's objects"
    bl_options = {'INTERNAL'}

    job: bpy.props.IntProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        job = job_of(self.job)
        if job is not None:
            job['open'] = not job['open']
        return {'FINISHED'}


def _fmt(seconds):
    seconds = max(0, int(seconds))
    return f'{seconds // 60}:{seconds % 60:02d}'


_icons = None  # the preview collection of the green tick and the red cross
# decision 76 (a label's text has no colour of its own): per state its colour and its strokes, in 32 x 32
ICON_STROKES = {DONE: ((0.3, 0.85, 0.35), (((7.0, 16.0), (13.0, 9.5)), ((13.0, 9.5), (25.0, 22.5)))),
                FAILED: ((0.95, 0.25, 0.2), (((8.0, 8.0), (24.0, 24.0)), ((8.0, 24.0), (24.0, 8.0))))}


def state_icon(state):
    """The icon arguments of a job's title: a finished job's green tick, a failed one's red cross, else Blender's."""
    if _icons is not None and state in _icons:
        return dict(icon_value=_icons[state].icon_id)
    return dict(icon=STATE_ICONS[state])


def _make_icons():
    global _icons
    import bpy.utils.previews
    _icons = bpy.utils.previews.new()
    size = 32
    for state, (colour, strokes) in ICON_STROKES.items():
        pixels = []
        for y in range(size):
            for x in range(size):
                near = 1e9
                for (ax, ay), (bx, by) in strokes:
                    dx, dy, px, py = bx - ax, by - ay, x + 0.5 - ax, y + 0.5 - ay
                    f = min(max((px * dx + py * dy) / (dx * dx + dy * dy), 0.0), 1.0)
                    near = min(near, ((px - f * dx) ** 2 + (py - f * dy) ** 2) ** 0.5)
                alpha = min(max(2.6 - near, 0.0), 1.0)
                pixels += (*(c * alpha for c in colour), alpha)  # Blender draws icons with premultiplied alpha
        icon = _icons.new(state)
        icon.icon_size = (size, size)
        icon.icon_pixels_float = pixels


def queue_title():
    n = len(pending())
    if Q['state'] == 'RUNNING':
        return f'Jobs Queue (Running, {n} Pending)'
    if Q['state'] == 'PAUSED':
        return f'Jobs Queue (Paused, {n} Pending)'
    return f"Jobs Queue ({n} Job{'s' if n != 1 else ''} Pending)"


def draw_queue(layout, context):
    """Bake-panel journal decision 29, minimal (hand-off 2): the jobs in click order, Run, Pause or Resume, Cancel,
    Clear, the overall bar and the running job's own."""
    layout = layout.box().column()  # decision 75: always shown, a box as the preview's
    layout.label(text=queue_title())
    if not Q['jobs']:  # decision 67: no buttons without a job
        layout.label(text='No job: Enqueue adds one', icon='INFO')
        return
    row = layout.row(align=True)
    if Q['state'] == 'PAUSED':
        row.operator('fss.ao_queue_run', text='Resume', icon='PLAY')
    elif Q['state'] == 'RUNNING':
        row.operator('fss.ao_queue_pause', icon='PAUSE')
    else:
        row.operator('fss.ao_queue_run', icon='PLAY')
    row.operator('fss.ao_queue_cancel', icon='CANCEL')
    row.operator('fss.ao_queue_clear', icon='TRASH')
    f, n_done, n_pending, spent, left = overall()
    layout.progress(factor=f, text=f"{n_done} Done, {n_pending} Pending, spent {_fmt(spent)}, left "
                    + (_fmt(left) if left is not None else '-'))
    if Q['pause'] and Q['state'] == 'RUNNING':
        layout.label(text='Pausing after the current tile', icon='PAUSE')
    ended = [j for j in Q['jobs'] if j['state'] in (DONE, FAILED, CANCELLED)]
    if ended:  # decision 78: the jobs that ended in one box, the pending, running and paused ones under it
        box = layout.box().column()
        for job in ended:
            draw_job(box, context, job)
    for job in Q['jobs']:
        if job not in ended:
            draw_job(layout, context, job)


def draw_job(layout, context, job):
    """A job: its arrow, state and name, time and X; under it, one step in, what it holds."""
    from . import ao_bake, ao_bake_panel
    col = layout.column()
    row = col.row(align=True)
    arrow = row.row(align=True)
    arrow.alignment = 'LEFT'
    arrow.scale_x = ao_bake_panel.ARROW_WIDTH
    arrow.operator('fss.ao_queue_toggle', text='', emboss=False,
                   icon='DOWNARROW_HLT' if job['open'] else 'RIGHTARROW').job = job['id']
    row.label(text=label(job), **state_icon(job['state']))
    right = row.row(align=True)
    right.alignment = 'RIGHT'
    if job['state'] in (DONE, FAILED, CANCELLED) and job['spent']:
        right.label(text=_fmt(job['spent']))
    if job['state'] != RUNNING:  # decision 77: a finished job too
        right.operator('fss.ao_queue_remove', text='', icon='X', emboss=False).job = job['id']
    box = ao_bake_panel.Body(col)  # what the job holds, one step in (decision 70)
    if job['state'] == RUNNING:
        col = box.column(align=True)
        col.progress(factor=job['progress'], text=f"{job['progress'] * 100:.0f} %")
        st = ao_bake._state(context)
        if job['kind'] == BAKE and st.running:
            col.label(text=st.current or '...')
            if st.n_tiles > 1:
                col.label(text=f'Tile {st.tile} of {st.n_tiles}')
            if st.n_poses > 1:
                col.label(text=f'Frame {max(st.pose, 1)} of {st.n_poses}')  # decision 12: Frames
        elif job['kind'] == APPLY and st.applying:
            col.label(text=f'{st.apply_material}: {st.apply_what}')
    if job['state'] == PAUSED and job.get('where'):
        box.label(text=f"Paused: {job['where']}", icon='PAUSE')
    for line in job['lines'][-4:] if job['state'] in (FAILED, CANCELLED, DONE) else ():
        box.label(text=line, icon='INFO' if job['state'] == DONE else 'ERROR')
    if job['state'] == DONE and job['kind'] == BAKE and (job['blend'] or job.get('to_blend')):  # decision 29
        row = box.row()  # hand-off 8: this job's objects' last blend, whatever is selected
        row.enabled = bool(ao_bake.blend_undo_stems(context, ao_bake.job_undo_objects(job['id']) or []))
        row.operator('fss.ao_blend_undo', icon='LOOP_BACK').job = job['id']
    if job['open']:
        col = box.column(align=True)
        for r in job['objects']:
            orow = col.row(align=True)
            text = r['name'] + (f": {r['result']}" if r['result'] else '') + (
                f" ({r['reason']})" if r['reason'] else '')
            orow.alert = r['result'] == 'failed'
            orow.label(text=text, icon='OBJECT_DATA')
            if job['state'] == PENDING:
                op = orow.operator('fss.ao_queue_remove', text='', icon='X', emboss=False)
                op.job, op.name = job['id'], r['name']
        if job['kind'] == BAKE and job['blend']:
            col.label(text=f"Frame {job['frame'][0]}")


@bpy.app.handlers.persistent
def _on_load_pre(*_args):
    """Decision 29: the queue is gone when a file opens; a paused master's kept tiles with it."""
    try:
        if any(j['state'] == PAUSED for j in Q['jobs']) and bpy.data.filepath:
            store.drop_paused()
    except Exception:  # noqa: BLE001
        pass
    reset()


CLASSES = (FSS_OT_AOQueueRun, FSS_OT_AOQueuePause, FSS_OT_AOQueueCancel, FSS_OT_AOQueueClear, FSS_OT_AOQueueRemove,
           FSS_OT_AOQueueToggle)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    _make_icons()
    if _on_load_pre not in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.append(_on_load_pre)


def unregister():
    global _icons
    if _icons is not None:
        bpy.utils.previews.remove(_icons)
        _icons = None
    if _on_load_pre in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_on_load_pre)
    reset()
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
