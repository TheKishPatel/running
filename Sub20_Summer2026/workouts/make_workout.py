#!/usr/bin/env python3
r"""Build Apple .workout files (outdoor run) that open on the iPhone and sync to the Watch.

  make_workout.py 2026-12-31 "3x1km @ 4:20" \
      --warmup "2km pace=5:45-6:15 '6:15 to 5:45'" \
      --block "3 x 1km avgpace=4:17-4:23 'Aim 4:20' / 90s 'Easy jog'" --cooldown "1km 'Easy'"
  make_workout.py --show FILE      decode a file to readable text
  make_workout.py --selftest       must reproduce reference/known_good_3x1km.workout exactly

STEP  = GOAL [ALERT] ['label']
GOAL  = 2km | 400m | 90s
ALERT = pace=5:55-6:30 (current pace) | avgpace=4:17-4:23 | hr=120-140      (one per step)
BLOCK = "[N x] WORK STEP [/ RECOVERY STEP]"

The name on the watch is always "<Day> <date> · <title>", so it is unique per session.
Format is undocumented by Apple: field map taken from the reference file. HR alerts have not been
opened on the athlete's phone yet.
"""
import argparse, datetime, pathlib, re, struct, sys, uuid

HERE = pathlib.Path(__file__).resolve().parent

def vint(n):
    out = bytearray()
    while n > 127:
        out.append(n & 127 | 128); n >>= 7
    return bytes(out + bytes([n]))
def num(f, n): return vint(f << 3) + vint(n)
def dbl(f, x): return vint(f << 3 | 1) + struct.pack('<d', x)
def msg(f, b):
    b = b.encode() if isinstance(b, str) else b
    return vint(f << 3 | 2) + vint(len(b)) + b
def qty(unit, x): return num(1, unit) + dbl(2, x)

def secs(p):
    m, s = p.split(':'); return int(m) * 60 + int(s)
def speed(sec): return msg(1, qty(1, 1000 / sec)) + msg(2, qty(1, 1.0))   # metres per 1 s

STEP = re.compile(r"^(\d+(?:\.\d+)?)(km|m|s)(?:\s+(pace|avgpace|hr)=([\d:]+)-([\d:]+))?(?:\s+'([^']*)')?$")
def step(text):
    m = STEP.match(text.strip())
    if not m: sys.exit(f'Cannot read step: {text!r}')
    n, unit, kind, a, b, label = m.groups(); n = float(n)
    if unit == 's': goal = num(1, 1) + msg(2, qty(1, n))
    else: goal = num(1, 3) + msg(4, qty(2 if unit == 'km' else 1, n))
    out = msg(1, goal)
    if kind == 'hr':
        lo, hi = sorted((float(a), float(b)))
        out += msg(2, num(1, 5) + num(2, 2) + msg(7, msg(2, msg(1, dbl(1, lo)) + msg(2, dbl(1, hi)))))
    elif kind:
        fast, slow = sorted((secs(a), secs(b)))
        out += msg(2, num(1, 1 if kind == 'avgpace' else 2) + num(2, 2)
                   + msg(4, msg(2, msg(1, speed(slow)) + msg(2, speed(fast)))))
    return out + (msg(3, label) if label else b'')

def block(text):
    m = re.match(r'^\s*(\d+)\s*x\s+(.*)$', text)
    reps, rest = (int(m[1]), m[2]) if m else (1, text)
    parts = re.split(r"\s+/\s+(?=\d)", rest)
    if len(parts) > 2: sys.exit(f'One work and one recovery step per block: {text!r}')
    return b''.join(msg(1, num(1, i + 1) + msg(2, step(p))) for i, p in enumerate(parts)) + num(2, reps)

def build(name, warmup, blocks, cooldown, uid=None):
    uid = uid or str(uuid.uuid5(uuid.NAMESPACE_URL, 'sub20/' + name)).upper()
    w = num(1, 37) + num(2, 3) + msg(3, name)          # 37 = running, 3 = outdoor
    if warmup: w += msg(4, step(warmup))
    for b in blocks: w += msg(5, block(b))
    if cooldown: w += msg(6, step(cooldown))
    return msg(9, uid) + msg(11, w) + num(1000, 1) + num(1002, 5)

# ---- decode -------------------------------------------------------------------------------------
def parse(b):
    def rd(i):
        r = s = 0
        while True:
            c = b[i]; i += 1; r |= (c & 127) << s; s += 7
            if c < 128: return r, i
    i, out = 0, {}
    while i < len(b):
        k, i = rd(i); f, w = k >> 3, k & 7
        if w == 0: v, i = rd(i)
        elif w == 1: v = struct.unpack('<d', b[i:i + 8])[0]; i += 8
        elif w == 2: n, i = rd(i); v = b[i:i + n]; i += n
        else: raise ValueError(f'wire type {w}')
        out.setdefault(f, []).append(v)
    return out
def show_step(b):
    s = parse(b); g = parse(s[1][0]); q = parse(g[2][0] if 2 in g else g[4][0])
    unit = {1: 's', 2: 'min'} if g[1] == [1] else {1: 'm', 2: 'km', 5: 'mi'}
    out = f'{q[2][0]:g}{unit[q[1][0]]}'
    if 2 in s:
        a = parse(s[2][0]); kind = {1: 'avgpace', 2: 'pace', 5: 'hr'}[a[1][0]]
        r = parse(parse(a[7 if kind == 'hr' else 4][0])[2][0])
        if kind == 'hr': lo, hi = (f'{parse(r[i][0])[1][0]:g}' for i in (1, 2))
        else:
            t = [round(1000 / parse(parse(r[i][0])[1][0])[2][0]) for i in (2, 1)]
            lo, hi = (f'{x // 60}:{x % 60:02d}' for x in t)
        out += f' {kind}={lo}-{hi}'
    return out + (f" '{s[3][0].decode()}'" if 3 in s else '')
def show(data):
    w = parse(parse(data)[11][0]); lines = [w[3][0].decode()]
    if 4 in w: lines.append('  warm-up   ' + show_step(w[4][0]))
    for b in w.get(5, []):
        p = parse(b); lines.append(f'  {p[2][0]} x       ' + ' / '.join(show_step(parse(x)[2][0]) for x in p[1]))
    if 6 in w: lines.append('  cool-down ' + show_step(w[6][0]))
    return '\n'.join(lines)

def selftest():
    ref = (HERE / 'reference/known_good_3x1km.workout').read_bytes()
    mine = build('3 × 1 km @ 4:20/km', "2km pace=5:45-6:15 '6:15 → 5:45/km'",
                 ["3 x 1km avgpace=4:17-4:23 'Aim 4:20/km' / 90s 'Easy jog'"], "1km 'Easy'",
                 uid=parse(ref)[9][0].decode())
    if mine != ref: sys.exit('SELFTEST FAILED: output differs from the known-good file')
    print('selftest ok: byte-identical to the known-good file')

if __name__ == '__main__':
    if sys.argv[1:2] == ['--selftest']: selftest(); sys.exit()
    if sys.argv[1:2] == ['--show']: print(show(pathlib.Path(sys.argv[2]).read_bytes())); sys.exit()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('date'); ap.add_argument('title')
    ap.add_argument('--warmup'); ap.add_argument('--block', action='append', default=[], required=True)
    ap.add_argument('--cooldown'); ap.add_argument('--force', action='store_true', help='replace an existing file')
    a = ap.parse_args()
    d = datetime.date.fromisoformat(a.date)
    name = f'{d:%a} {d.day} {d:%b} · {a.title}'
    slug = re.sub(r'[^a-z0-9]+', '_', a.title.lower().replace(':', 'm')).strip('_')
    path = HERE / f'{d}_{d:%a}_{slug}.workout'.lower()
    clash = [p.name for p in HERE.glob('*.workout') if show(p.read_bytes()).split('\n')[0] == name and p != path]
    if clash: sys.exit(f'Name already used by {clash}')
    if path.exists() and not a.force: sys.exit(f'{path.name} exists. Use --force to replace it')
    path.write_bytes(build(name, a.warmup, a.block, a.cooldown))
    print(path); print(show(path.read_bytes()))
