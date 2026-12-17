# Making Chat → Inspect → Graph Feel 3D With Levels

A design proposal for giving the Skynet action graph a sense of depth and
altitude, without replacing the conversation view or the vendored graph engine.

## The reframe

Right now Chat → Inspect → Graph is three tabs looking at the same object from
different distances. The graph already has levels — `Overview / Actions /
Details`, turn isolation, stack expansion, group expansion — but they're
expressed as *visibility changes on a flat plane*.

The creative move is to stop treating those as filters and treat them as
**altitude**:

> **Chat is the surface. Inspect is the cutaway. Graph is the exploded view.
> One conversation you descend through, not three tabs you switch between.**

Give the graph a real vertical axis and the whole flow stops feeling like
navigation and starts feeling like **going inside the thing**.

---

## The spatial grammar

Keep X as time. Give Z a meaning:

- **X** — turns, left to right (as now)
- **Y** — lanes: prompt rail, agent hub, action shelf (as now)
- **Z** — abstraction / evidence

Each turn becomes a thin **plate**. The layers above it separate as you descend:

```text
Overview     ▭▭▭▭▭▭▭▭▭▭▭▭        plates collapsed, almost flat
Actions      ▭   ▭   ▭   ▭        agent + action layers lift
Details      ▭    ▭    ▭          member rows fan out, stacks telescope
```

Concretely:

- **Plate** = one turn/segment. Prompt and reply sit *on* it.
- **Agent hub** lifts slightly above the plate.
- **Action groups** lift further, as fins or trays.
- **Member rows** fan out above the fins at Details.
- **Diff versions** become a vertical **core column** — v1 at the bottom, latest
  on top. Expanding a stack telescopes it upward.
- **Subagents** are nested drawers or side chambers docked to the plate — a
  graph inside a graph.

Now "levels" aren't hidden behind zoom thresholds. They're physically stacked,
and you can see how far down you are.

---

## The hero moment: one unbroken camera move

This is the thing worth designing first.

1. In **Chat**, you click Inspect on a message.
2. The message card **lifts off the thread**, tilts into an isometric plane, and
   extrudes into a slab. The rest of the conversation recedes into a dim grid
   floor.
3. In **Inspect**, the slab is the turn's anatomy — Activity and Graph are two
   faces of the same object.
4. Switch to **Graph**: the single slab slides forward and the other turns fan
   out around it like a deck of cards being spread. The camera pitches from
   top-down to ~40°.

That transition alone would sell the entire metaphor. Everything after it is
refinement.

---

## How existing controls become physical

| Today | Becomes |
| --- | --- |
| `Depth: Overview/Actions/Details` | **Altitude** — layers separate, camera pitches, ancestors fog out |
| Turn chips | **Lift this plate** — selected turn rises, others sink and desaturate |
| `Expand all` / `Collapse all` | **Extrude / settle** the whole scene |
| Diff stack expand | **Excavate / telescope** the version column |
| Group expand | **Unfold** the action tray |
| Follow live | The newest plate **assembles itself** at the right edge |
| Zoom thresholds | Secondary assist only; explicit altitude is primary |

That last point matters: zoom-to-reveal is clever but disorienting. Make the
levels *named and clickable*, with zoom as a shortcut.

Add an **altitude ladder** rail — a vertical breadcrumb:
`Surface › Turn 4 › Actions › app.py v2`. You are a dot on it. PgUp/PgDn, Enter
to drill, Esc to surface.

---

## Cheap 3D cues that actually work

You don't need a 3D engine for this. The existing `QGraphicsView` + orthographic
projection gets 90% of the feel:

- **Orthographic, not perspective.** Project `(x, y, z)` to an
  isometric/dimetric plane. No vanishing-point distortion, no wobbly text.
- **Billboard the cards.** Structure moves in 3D; card faces stay screen-aligned.
  This is the single most important rule — skew the plane, never the prose.
- **Extruded plate edges + side faces.** A parallelogram floor plus a thin
  colored side reads as a slab instantly.
- **Contact shadows + ambient occlusion** between stacked diff layers.
- **Depth fog / rack focus.** Ancestor layers go translucent and slightly
  blurred when you descend — like macro photography.
- **Parallax grid.** Background grid projected at a different scale, drifting
  gently on pan.
- **Staggered lift on reveal.** Cards extrude in sequence rather than fading
  together. The existing `_NodePulse` and edge draw-on animators can become
  *vertical* energy pulses between layers.
- **Hover = small rise + larger shadow.** One of the highest value-per-line
  cues.

**Make Z mean data, not decoration:** agent tower height = context tokens,
action fin height = duration, diff column height = revision count, plate
thickness = turn activity. Then the skyline is a chart, not a gimmick.

---

## Three flavors worth considering

**A. Strata / Exploded Diorama (recommended)**
Turn plates with detachable layers, diff core columns, subagent drawers. Best
balance of legibility, reuse of the current layout, and genuine "levels." Fits
`stabilize_layout` naturally.

**B. The Descent / Core Sample**
A more cinematic, one-turn-at-a-time drill: each turn is a vertical borehole,
each level a cross-section, fog increasing with depth. Gorgeous, but you lose
simultaneous multi-turn context.

**C. Dollhouse Cutaway**
Turns as rooms, actions as furniture, subagents as wings. Most playful and most
memorable spatially, but needs bespoke art and risks reading as decorative
rather than analytical.

Avoid **free-orbit true 3D** as the default. It breaks text, wrecks edge
hit-testing, and gets expensive fast. If you want it, make it a "hero mode" for
export only.

---

## Guardrails

- Text never skews. Structure is 3D; content stays 2D.
- One camera move per navigation. Don't animate every live rebuild.
- Never hide diffs behind depth — they're the outcome, not a detail.
- Keep a **Flat view** toggle and reduced-motion mode.
- Orthographic export: add an isometric "hero snapshot" alongside today's flat
  PNG.
- Persist altitude per conversation, like a reading position.

---

## A phased path

1. **Tilt + plates.** Add an orthographic projection layer, one plate per turn,
   shadows, billboard lift. No data changes.
2. **Altitude ladder.** Replace the Depth cycle with Surface / Structure /
   Evidence / Revisions; descend/ascend with breadcrumb.
3. **Meaningful Z.** Diff columns, action fins, data-driven heights, turn lift.
4. **The hero transition** from Chat → Inspect → Graph.
5. **Subagent wells** and nested mini-plates.

The pitch to put on a slide: **"A conversation you can walk down into."**
