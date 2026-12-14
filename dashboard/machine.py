"""
Drawings for the public pages: the sorting machine on the homepage and the sound waves.

The machine is seen from the front, as it is built: an open chamber with two clear boards, a
microphone beside them, the swing chute, and five bins in their real order. It plays once
per chosen material: the item lands, its recorded sound is drawn, the chute turns, the
boards part and the item drops. Without animation the last moment is shown.
"""
import math

from sounds import IMPACTS

BINS = ["glass", "metal", "plastic", "paper", "reject"]      # left to right, as built
CX, FLOOR, PIVOT, BIN_TOP, GAP, REACH = 470, 213, 300, 478, 116, 156
SECONDS = 4.4

# each item stands on (0, 0); .body is the filled outline, .detail the lines on it
ITEMS = {
    "glass": '<path class="body" d="M-20 0H20a6 6 0 0 0 6-6V-50C26-66 10-68 9-84V-106H-9V-84C-10-68 '
             '-26-66-26-50V-6a6 6 0 0 0 6 6Z"/><path class="detail" d="M-10-99H10M-17-46V-12"/>',
    "metal": '<path class="body" d="M-25-5V-75L-20-82H20L25-75V-5L20 0H-20Z"/>'
             '<path class="detail" d="M-25-75H25M-25-7H25M-14-64V-18"/>',
    "plastic": '<path class="body" d="M-22 0H22a5 5 0 0 0 5-5V-28L23-36L27-44V-62C27-76 11-78 10-90'
               'V-100H-10V-90C-11-78-27-76-27-62V-44L-23-36L-27-28V-5a5 5 0 0 0 5 5Z"/>'
               '<path class="detail" d="M-12-92H12M-23-36H23M-26-60H26"/>',
    "paper": '<path class="body" d="M-40 0V-50L-30-62H42V-12L32 0Z"/>'
             '<path class="detail" d="M-40-50H32V0M32-50L42-62M-9-50V-32H5V-50"/>',
}


def wave(name, x, y, width, height, toward=1):
    """SVG path data of a recorded impact. toward=-1 draws it from right to left."""
    pairs = IMPACTS[name]
    step = width / len(pairs)
    return "".join(f"M{x + toward * (i + .5) * step:.1f} {y - max(.6, up / 100 * height / 2):.1f}"
                   f"V{y + max(.6, down / 100 * height / 2):.1f}"
                   for i, (up, down) in enumerate(pairs))


def wave_svg(name, width=240, height=56):
    return (f'<svg class="eb-wave {name}" viewBox="0 0 {width} {height}" aria-hidden="true">'
            f'<path d="{wave(name, 0, height / 2, width, height - 4)}"/></svg>')


def stage(name):
    """The machine sorting one item into its own bin."""
    bins = "".join(
        f'<g class="bin{" hit" if b == name else ""}">'
        f'<path d="M{x - 49} {BIN_TOP}L{x - 43} 568H{x + 43}L{x + 49} {BIN_TOP}"/>'
        f'<path class="rim" d="M{x - 52} {BIN_TOP}H{x + 52}"/>'
        f'<text x="{x}" y="598" text-anchor="middle">{b.title()}</text></g>'
        for b, x in ((b, CX + (i - 2) * GAP) for i, b in enumerate(BINS)))
    rings = "".join(f'<ellipse class="ring r{i}" rx="{46 + 30 * i}" ry="{7 + 5 * i}"/>' for i in range(3))
    label = (f"Illustration of the machine: a {name} item lands on two clear boards, the microphone "
             f"records the sound, and the chute sends the item to the {name} bin")
    return (
        f'<div class="eb-stage play-{name}" role="img" aria-label="{label}">'
        f'<svg viewBox="0 0 764 612">'
        f'<rect class="back" x="166" y="22" width="597" height="588" rx="22"/>'
        f'<path class="wave" d="{wave(name, 326, 130, 306, 160, toward=-1)}"/>'
        f'<path class="lead" d="M12 130H326"/>'
        f'<path class="shelf" d="M184 569H746"/>'
        f'<path class="post" d="M{CX - 7} 226H{CX + 7}V569H{CX - 7}Z"/>'
        f'{bins}'
        f'<g transform="translate({CX} {FLOOR})"><g class="item">{ITEMS[name]}</g></g>'
        f'<g transform="translate({CX} {PIVOT})"><g class="chute">'
        f'<path class="glass" d="M-34-26L-23 8V{REACH}H23V8L34-26Z"/>'
        f'<path class="edge" d="M-34-26L-23 8V{REACH}M34-26L23 8V{REACH}"/>'
        f'<circle class="hub" r="8"/></g></g>'
        f'<g transform="translate({CX} {FLOOR + 2})">{rings}</g>'
        f'<path class="glass" d="M348 62H592V{FLOOR + 14}H348Z"/>'
        f'<path class="shine" d="M366 78V{FLOOR - 16}M378 78V128"/>'
        f'<path class="edge" d="M348 62V{FLOOR + 14}M592 62V{FLOOR + 14}"/>'
        f'<rect class="board left" x="354" y="{FLOOR}" width="114" height="9" rx="2"/>'
        f'<rect class="board right" x="472" y="{FLOOR}" width="114" height="9" rx="2"/>'
        f'<g class="mic"><rect x="334" y="118" width="20" height="24" rx="6"/>'
        f'<circle cx="344" cy="130" r="3.4"/></g>'
        f'</svg></div>')


def stage_css():
    """Movements for every material. Each material has its own animation names, so choosing
    another one starts the drawing again."""
    out = []
    for name in ITEMS:
        dx = (BINS.index(name) - 2) * GAP
        turn = math.degrees(math.atan2(-dx, BIN_TOP - PIVOT))
        tip_x = -math.sin(math.radians(turn)) * REACH
        tip_y = PIVOT + math.cos(math.radians(turn)) * REACH - FLOOR
        end = f"translate({dx}px,{564 - FLOOR}px) scale(.74)"
        chute, run = f"rotate({turn:.1f}deg)", f"{SECONDS}s .25s both"
        p = f".play-{name}"
        out.append(f"""
{p} .item {{ transform: {end}; animation: item-{name} {run}; }}
{p} .chute {{ transform: {chute}; animation: chute-{name} {run}; }}
{p} .left {{ transform: translateX(-76px); animation: left-{name} {run}; }}
{p} .right {{ transform: translateX(76px); animation: right-{name} {run}; }}
{p} .wave {{ animation: wave-{name} {run}; }}
{p} .ring {{ animation: ring-{name} {run}; }}
{p} .hit path {{ animation: hit-{name} {run}; }}
@keyframes item-{name} {{
  0% {{ transform: translateY(-190px); opacity: 0; animation-timing-function: cubic-bezier(.5,0,.9,.6); }}
  4% {{ opacity: 1; }}
  12% {{ transform: none; animation-timing-function: ease-out; }}
  14.5% {{ transform: translateY(-9px); animation-timing-function: ease-in; }}
  17%, 63% {{ transform: none; animation-timing-function: cubic-bezier(.5,0,.9,.6); }}
  71% {{ transform: translateY({PIVOT + 34 - FLOOR}px) rotate({turn * .5:.1f}deg) scale(.6); animation-timing-function: linear; }}
  82% {{ transform: translate({tip_x:.0f}px,{tip_y:.0f}px) rotate({turn:.1f}deg) scale(.6); }}
  90%, 100% {{ transform: {end}; opacity: 1; }}
}}
@keyframes chute-{name} {{ 0%, 38% {{ transform: none; animation-timing-function: cubic-bezier(.4,0,.2,1); }} 52%, 100% {{ transform: {chute}; }} }}
@keyframes left-{name} {{ 0%, 55% {{ transform: none; animation-timing-function: cubic-bezier(.4,0,.2,1); }} 63%, 100% {{ transform: translateX(-76px); }} }}
@keyframes right-{name} {{ 0%, 55% {{ transform: none; animation-timing-function: cubic-bezier(.4,0,.2,1); }} 63%, 100% {{ transform: translateX(76px); }} }}
@keyframes wave-{name} {{ 0%, 12% {{ clip-path: inset(0 0 0 100%); animation-timing-function: linear; }} 34%, 100% {{ clip-path: inset(0); }} }}
@keyframes ring-{name} {{ 0%, 11.9% {{ opacity: 0; transform: scale(.3); }} 12% {{ opacity: .9; transform: scale(.3); animation-timing-function: cubic-bezier(.1,.7,.2,1); }} 34%, 100% {{ opacity: 0; transform: none; }} }}
@keyframes hit-{name} {{ 0%, 86% {{ fill: var(--page); stroke: var(--line2); }} }}""")
    return "\n".join(out)
