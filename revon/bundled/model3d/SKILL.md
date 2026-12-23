---
name: model3d
version: 1.1.0
description: 3D 建模与 VisFunc 原图精细建模 — reference contours and textures, model3d_build STL/OBJ/glTF export
allowed-tools: [model3d_trace_layers, model3d_build, model3d_inspect, read_file, list_dir]
---
# 3D modelling playbook (model3d)

Use `model3d_build` for every 3D model request. Never write STL/OBJ text or vertex lists by
hand: the tool compiles a short JSON spec, checks the mesh and writes the file in one call.

## Loop: plan → build → check → export
1. **Plan (no tool call).** Fix the units (default mm), the overall size and every key dimension
   the user gave. Decide the part tree: base solid, added parts (union), cut features (difference).
   Ask for missing measured dimensions. State any assumptions for concept models.
2. **Build + check + export in one call.** Call `model3d_build` with `spec`, `path`
   (`models/<name>.stl` for printing, `.glb` for games/web, add `formats` for more) and an
   `expect` block restating the request: `{"size":[40,40,10],"through_holes":1}`.
3. **Read the result.** `checks: PASS` with every `expect` line ok → done. Otherwise fix exactly
   what the `problem:`/`expect ... FAIL` lines name and call again with the same `path`.
   Do not re-read or inspect the file: the result already re-read it.
   Keep the plan short: approximate angles with rounded coordinates instead of long derivations.
4. **Answer** with the file path(s), the measured size, and any assumption you made.
   Keep each build confined to one reviewed part or assembly.

## Spec essentials
- `{"units":"mm","model":NODE}`. Transforms on any node: `translate`, `rotate` (degrees, X→Y→Z),
  `scale`, `mirror`; `name` labels a part in the report.
- Placement (OpenSCAD habits): `box` spans origin→size (`center:true` centres it); `cylinder`
  stands on z=0 around the Z axis. Gear, circle and regular_polygon profiles are centred.
- `difference`: first child is the base, the rest are cut away. **Cutters must overshoot**:
  for a through-hole in a 10 mm plate use `h:12` and `translate z:-1`.
- Parts that only touch along an edge make non-manifold geometry: overlap them by ≥0.5 mm and
  wrap them in `union`. Separate solids placed by `translate` alone stay separate shells.
- Repeated features: `linear_array` (`step`), `polar_array` (around Z through the origin; move
  the child out with `translate` first), `mirror_copy` for symmetric parts.
- Profiles for `extrude`/`revolve`: `polygon` (points counter-clockwise or not, no crossings),
  `rect` (with corner `radius`), `circle`, `regular_polygon`, `gear` (`teeth` + `module` or
  `outer_diameter`); `holes` cut through an extrusion. `revolve` profiles live in the (r, z)
  half-plane with r ≥ 0 (x = distance from the axis).
- Curves: default ≈ one facet per 1.5 mm; set `segments` only when needed.

## Units, scale, printability (purpose "print", the default)
- STL/OBJ are written in mm whatever `units` says; glTF in metres, Y up. A 2 m table is
  `{"units":"m"}` or 2000 mm — never 2 mm.
- Rest the model on z=0; put the largest flat face down; keep overhangs ≤45° or accept supports.
- FDM minimums: walls ≥1.2 mm; holes +0.2–0.4 mm clearance (M3 hole d 3.2–3.4); bed ≈ 220–250 mm.

## Recipes
- Stands, brackets, hooks, L/Z profiles: draw the side outline as ONE `polygon` with points
  `[depth, height]` (round to 0.5 mm, no trigonometry essays) and extrude it to the width with
  `"rotate":[90,0,90]` — width runs along X, depth along Y, height along Z, one solid by construction.
- Plate with a hole: `difference` of `box` and a `cylinder` overshooting top and bottom.
- Gear: `extrude` a `gear` profile with a `holes:[{"shape":"circle","d":5}]` bore.
- 有机角色：用 model3d_trace_layers 提供部件粗轮廓、厚度和偏移。VisFunc 按原图细化轮廓，GLB 保留五官和衣褶材质。单图侧背为推断。
- Bowl/vase/cup: `revolve` a closed wall profile.
- Existing file from the user: `tool_search` "model3d_inspect", then call it with `expect` to
  check size and watertightness.
