"""Agent tools for 3D modelling, inspection and read-only VisFunc profile extraction.

Host-owned, standard-library tools (``revon.model3d``). ``model3d_build``
is a write tool: its ``path`` goes through the same Policy gate, workspace
write lock, checkpoint snapshot and post-write feedback as ``write_file``;
sibling outputs (extra formats, the preview PNG) are confined to the same
directory and stem. The Blender tool delegates sculpting to the local Blender runtime.

Why a tool and not a prompt: hand-written vertex lists are where models lose
turns (wrong winding, open seams, a hole that is not through, numbers off by
the units). Here the model states *what* it wants, and one result carries the
file, its re-read proof, the measured dimensions, topology checks and its own
stated expectations as pass/fail lines — so a fix is one more call, not a
read/compute/guess detour.
"""
from __future__ import annotations

import os
from hashlib import sha256
import tempfile
from pathlib import Path
from typing import Any

BUILD_DESCRIPTION = (
    "Build a 3D model from a JSON spec (parametric solids + booleans), check it and export it in ONE call. "
    "Writes `path` (.stl/.obj/.glb/.gltf) and <name>.preview.png; the result reports size, watertightness, "
    "through-holes, volume, printability, ASCII top/front views and pass/fail for `expect`. "
    "Use this instead of writing vertices or STL text by hand.\n"
    'Spec: {"units":"mm","model":NODE}. Ops: box{size[x,y,z],center} | cylinder{h, r|d, or r1+r2 (d1+d2) '
    "for a cone, segments, center} | sphere{r|d} | torus{major,minor} | extrude{profile,height,scale_top} | "
    "revolve{profile in the (r,z) half-plane, angle} | union/difference/intersection{children:[...]} "
    "(difference = first child minus the rest) | linear_array{child,count,step[x,y,z]} | "
    "polar_array{child,count,angle} | mirror_copy{child,normal} | polyhedron{points,faces}. "
    'Organic/display: assembly{children} keeps independent solids without a boolean; use purpose="visual". '
    'sweep{points:[[x,y,z],...],radii:[...],segments} for horns or curved strands. '
    'relief{outline:[[x,z],...],thickness,depth,offset,detail} for rounded silhouette parts, negative Y is front. '
    'Any node accepts color:[r,g,b] in 0..1 for GLB/gltf. '
    "Every node may add translate[x,y,z], rotate[x,y,z] (degrees), scale, mirror[nx,ny,nz], name. "
    "Profiles: {shape: polygon{points} | rect{size[w,h],center,radius} | circle{r|d} | "
    "regular_polygon{sides,r|d} | gear{teeth, module|pitch_diameter|outer_diameter}, holes:[profile], "
    "translate[x,y], rotate}. Placement follows OpenSCAD: box starts at the origin corner, cylinder stands "
    "on z=0 centred on Z. Make cutters overshoot the faces they cut (e.g. h+2, translate z -1)."
)

EXPECT_SCHEMA = {
    "type": "object",
    "description": "What the user asked for, checked against the result: size [x,y,z] (null = any), "
                   "through_holes, shells, volume, max_size [x,y,z], tolerance (default 0.01). "
                   "contact_groups=1 additionally requires a connected surface assembly. "
                   "contact_tolerance_mm (0..10, default 0) alone requests a contact report with nearest gaps.",
}


def journal_arguments(args):
    """Omit transport-only pixels after the original request has been hashed and executed."""
    out = args.copy()
    def image_summary(data):
        if not isinstance(data,dict) or 'reference_base64' not in data:
            return data
        return {**data,"reference_base64":"[image omitted]"}
    if "_source" in out:
        out["_source"] = image_summary(out["_source"])
    spec = out.get("spec")
    if isinstance(spec,dict):
        spec = image_summary(spec)
        if isinstance(spec.get("front_surface"),dict) and "jpeg" in spec["front_surface"]:
            spec = {**spec,"front_surface":{**spec["front_surface"],"jpeg":"[image omitted]"}}
        if "sculpt" in spec:
            spec = {**spec,"sculpt":image_summary(spec["sculpt"])}
        out["spec"] = spec
    if isinstance(spec,str) and "reference_base64" in spec:
        out["spec"] = "[embedded image spec omitted, see request_digest]"
    script = out.get("script")
    if isinstance(script,str) and "kit.bind_reference_mask(" in script:
        out["script"] = "\n".join("[reference mask omitted]" if s.startswith("kit.bind_reference_mask(")
                                  else s for s in script.splitlines())
    return out


def _atomic_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".revon-model3d-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _size_label(n: int) -> str:
    return f"{n / 1024:.1f} KB" if n < 1024 * 1024 else f"{n / 1048576:.2f} MB"


def _file_version(path):
    if path is None:
        return None
    try:
        st = path.stat()
        return st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size
    except FileNotFoundError:
        return None


def _inspect_file(path, fmt, expect, purpose, cancel=None):
    from .model3d import analyze, decode
    from .secrets import read_public_bytes
    details = {}
    raw = read_public_bytes(path, limit=64 * 1024 * 1024)
    mesh = decode(raw, fmt, details=details)
    report = analyze(mesh, units="mm", expect=expect, purpose=purpose,cancel=cancel)
    report["sha256"] = sha256(raw).hexdigest()
    if "mesh_instances" in details:
        report["scene"] = details
        if not details.get("collapsed_triangles"):
            for item in report.get("contacts",{}).get("isolated",()):
                for key,label in [("example_face","part"),("main_face","main_part")]:
                    if key not in item:
                        continue
                    end = 0
                    for part in details["parts"]:
                        end += part["triangles"]
                        if item[key]<end:
                            item[label] = part["name"]
                            break
    if details.get("collapsed_triangles"):
        report["collapsed_triangles"] = details["collapsed_triangles"]
        report["problems"].append(f"{details['collapsed_triangles']} source triangle(s) collapse at coincident vertices.")
        report["passed"] = False
    return mesh, report


def _views(mesh, units: str, size: list[float], cols: int = 40) -> list[str]:
    from .model3d import ascii_view
    lines = []
    for view, axes, dims in (("top", "X right, Y up", (0, 1)), ("front", "X right, Z up", (0, 2))):
        rows = ascii_view(mesh, view, cols)
        if not rows:
            continue
        lines.append(f"{view} view ({axes}; {size[dims[0]]} x {size[dims[1]]} {units}; "
                     "blank = empty, '@' = nearest):")
        lines += ["  |" + row.ljust(cols) + "|" for row in rows]
    return lines


def _workspace_path(ctx, raw: str) -> Path:
    from .secrets import assert_public_path
    path = Path(ctx.policy.abs_path(raw)).resolve()
    root = Path(ctx.workspace).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"path escapes the workspace: {raw}")
    assert_public_path(path)
    return path


def _texture_source(ctx, spec):
    """A recipe always samples its original pixels, even with two concurrent builds."""
    from .secrets import read_public_bytes
    from .model3d.visfunc import LIMIT
    source = spec.get("texture_image")
    if not isinstance(source, str) or not source:
        raise ValueError("Missing texture_image.")
    if "reference_base64" in spec:
        import base64
        encoded = spec["reference_base64"]
        if not isinstance(encoded,str) or len(encoded) > (LIMIT*4)//3+4:
            raise ValueError("Embedded source exceeds the image budget.")
        data = base64.b64decode(encoded,validate=True)
        if not spec.get("source_sha256"):
            raise ValueError("Missing source digest.")
    else:
        path = _workspace_path(ctx, source)
        if not ctx.policy.allows_read(path) or not path.is_file():
            raise ValueError("Texture image is not readable in this workspace.")
        data = read_public_bytes(path, limit=LIMIT, root=ctx.workspace)
    if spec.get("source_sha256") and sha256(data).hexdigest() != spec["source_sha256"]:
        raise ValueError("参考图已改变，请重新测量后再建模。")
    return data


def _expect(args: dict[str, Any]):
    from .tools import ToolResult
    expect = args.get("expect")
    if expect is None:
        return {}, None
    if isinstance(expect, str):
        import json
        try:
            expect = json.loads(expect)
        except ValueError:
            return None, ToolResult(
                False, error="expect must be an object, e.g. {\"size\":[40,40,10]}",
                meta={"error_code": "invalid_input", "execution_state": "not_started"},
            )
    if not isinstance(expect, dict):
        return None, ToolResult(
            False, error="expect must be an object, e.g. {\"size\":[40,40,10]}",
            meta={"error_code": "invalid_input", "execution_state": "not_started"},
        )
    count = expect.get("contact_groups",1)
    gap = expect.get("contact_tolerance_mm",0.)
    if type(count) is not int or count < 1 or type(gap) not in (int,float) or not 0 <= gap <= 10:
        return None, ToolResult(False,error="contact_groups must be a positive integer and contact_tolerance_mm must be in [0,10].",
                                meta={"error_code":"invalid_input","execution_state":"not_started"})
    return expect, None


def register_model3d_tools(reg) -> None:
    from .tools import ToolResult
    from .policy import ToolEffect
    from .model3d import visfunc, visfunc_layers, turnaround

    @reg.tool("model3d_visfunc", visfunc.DESCRIPTION, trusted=True, read_only=True, deferred=True,
              effect=ToolEffect.FILE_READ, required=("path","width_mm"), schema=visfunc.FIELDS,
              tags=("3d", "visfunc", "cad", "silhouette", "精细建模", "剪影", "轮廓", "孔位", "旋转体"))
    def model3d_visfunc(args, ctx):
        from .secrets import read_public_bytes
        try:
            name = args.get("path")
            if not isinstance(name, str) or not name.strip():
                raise ValueError("Provide the path of an orthographic silhouette.")
            image = _workspace_path(ctx, name)
            if not ctx.policy.allows_read(image):
                raise PermissionError("Reading this silhouette is outside the active read scope.")
            raw = read_public_bytes(image, limit=visfunc.LIMIT, root=ctx.workspace)
            result = visfunc.measure(raw, args, ctx.cancellation)
            return ToolResult(True, visfunc.content(result))
        except (ImportError, OSError, ValueError, ArithmeticError, SyntaxError) as exc:
            return ToolResult(False, error=str(exc))

    @reg.tool("model3d_trace_layers", visfunc_layers.DESCRIPTION, trusted=True, read_only=True, deferred=False,
              effect=ToolEffect.FILE_READ, required=("path",), schema=visfunc_layers.FIELDS,
              tags=("3d", "visfunc", "organic", "character", "figurine", "精细建模", "分层", "角色", "手办"))
    def model3d_trace_layers(args, ctx):
        from .secrets import read_public_bytes
        try:
            name = args.get("path")
            if not isinstance(name, str) or not name.strip():
                raise ValueError("Provide the path of a reference image.")
            image = _workspace_path(ctx, name)
            if not ctx.policy.allows_read(image):
                raise PermissionError("Reading this reference image is outside the active read scope.")
            raw = read_public_bytes(image, limit=visfunc.LIMIT, root=ctx.workspace)
            result = visfunc_layers.measure(raw, args, ctx.cancellation)
            result.pop("guide_image_bytes", None)
            if "spec" in result:
                result["next_step"] = "把 spec 与 expect 直接交给 model3d_build，指定输出文件路径和用途。"
            return ToolResult(True, visfunc.content(result))
        except (ImportError, OSError, ValueError, ArithmeticError, SyntaxError) as exc:
            return ToolResult(False, error=str(exc))

    @reg.tool(
        "model3d_blender",
        (
            "A four-view sheet needs only reference_image, the measured turnaround object and output path. "
            "For custom models, run a Blender Python (bpy) sculpting script in headless Blender 4.x to build true multi-part "
            "3D characters, figurines, cascading hair locks, wings, chiseled granite pedestals, and embossed plaques, "
            "then export GLB/STL and render a 4-view studio preview (ThreeQuarter | Front / Side | Back).\n"
            "All helpers from `revon_bpy_kit` are PRE-IMPORTED (also available as `kit.*` and `revon_bpy_kit.*`):\n"
            "  - 4-view turnaround sheets: make_turnaround_4view_figurine(name, image_path, view_boxes_px=None, target_height_m=0.150)\n"
            "  - Single-view character/figurine photos (NEVER fake an anime face with spheres!): "
            "mapper = make_image_mapper(image_path, subject_bbox_px, target_height_m=0.150), "
            "make_unified_front_figurine(name, mapper, character_bbox_px, depth_regions, y_base=-0.006, thickness=0.026, front_mat=mapper.make_front_material(), side_back_mat=...), "
            "make_hair_cape_locks(name_prefix, crown_xyz, width_x, drop_z, back_bulge_y=0.017, count=9, hair_mats=[...], side_locks=True), "
            "make_dragon_wing(name, root_xyz, span_x, height_z, sweep_y=0.014, side=1, bone_mat=..., membrane_mat=...), "
            "make_sculpted_rock(), make_beveled_box(), make_embossed_plaque(center, w, h, d, lines, plate_mat, text_mat, divider_after=2)\n"
            "  - Core: clear_scene(), make_pbr_material(), make_stone_material(), make_bronze_material(), "
            "make_curve_strand(), make_ellipsoid(), export_model(OUT_GLB, stl_path=OUT_STL or None, blend_path=OUT_BLEND or None, preview_path=OUT_PREVIEW).\n"
            "Coordinates are in METRES, Z up, -Y is front. Set reference_image for a single-view mapper "
            "using REFERENCE_IMAGE. Reuse guide mask_edits. Inspect the returned preview with view_image."
        ),
        read_only=False, trusted=True, deferred=False,
        tags=("3d", "blender", "bpy", "sculpt", "character", "figurine", "精细建模", "角色", "手办", "雕塑"),
        schema={
            "script": {"type": "string", "description": "Complete Python (bpy) script. Omit with turnaround."},
            "turnaround": turnaround.SHEET_SCHEMA,
            "path": {"type": "string", "description": "Workspace output GLB path, e.g. models/thinker.glb."},
            "stl": {"type": "boolean", "description": "Also export sibling .stl (default true)."},
            "blend": {"type": "boolean", "description": "Also save editable .blend file (default false)."},
            "reference_image": {"type":"string", "description":"Single input attachment or workspace image. Bound as REFERENCE_IMAGE."},
            "mask_edits": visfunc_layers.FIELDS["mask_edits"],
            "expect": EXPECT_SCHEMA,
        },
        required=("path",),
    )
    def model3d_blender(args: dict[str, Any], ctx) -> ToolResult:
        import json as _json
        import shutil
        import subprocess
        import sys as _sys

        sheet_request=args.get("turnaround")
        try:
            args=turnaround.prepare_turnaround(args)
        except ValueError as exc:
            return ToolResult(False,error=str(exc),meta={"execution_state":"not_started","error_code":"invalid_input"})
        script_code = args.get("script")
        raw_path = args.get("path")
        if not isinstance(script_code, str) or not script_code.strip():
            return ToolResult(False, error="Specify a script or a measured turnaround with reference_image.",
                              meta={"execution_state":"not_started","error_code":"invalid_input"})
        if not isinstance(raw_path, str) or not raw_path.strip():
            return ToolResult(False, error="model3d_blender needs 'path', e.g. models/thinker.glb")
        if Path(raw_path).suffix.lower() != ".glb":
            return ToolResult(False, error="Blender output must be a GLB file.")
        expect, bad = _expect(args)
        if bad is not None:
            return bad

        # Locate Blender executable
        blender = shutil.which("blender")
        if not blender and _sys.platform == "win32":
            for base in (Path(r"C:\Program Files\Blender Foundation"), Path(r"C:\Program Files (x86)\Blender Foundation")):
                if base.is_dir():
                    found = sorted(base.glob("Blender*/blender.exe"), reverse=True)
                    if found:
                        blender = str(found[0])
                        break
        if not blender:
            return ToolResult(False, error="Blender 4.x not found on this machine; fall back to model3d_trace_layers + model3d_build.")

        try:
            out_glb = _workspace_path(ctx, raw_path)
            if "reference_image" in args:
                source = args["reference_image"]
                if not isinstance(source,str) or not source:
                    raise ValueError("reference_image must be a workspace path.")
                filename = _workspace_path(ctx,source)
                if not ctx.policy.allows_read(filename) or not filename.is_file():
                    raise ValueError("The requested reference file is unavailable in this workspace.")
                if sheet_request:
                    _texture_source(ctx,dict(texture_image=source,source_sha256=sheet_request["source_sha256"]))
                pre = f"REFERENCE_IMAGE = {filename.as_posix()!r}\n"
                if "make_image_mapper" in script_code or "ImageCoordMapper" in script_code:
                    raw = _texture_source(ctx,dict(texture_image=source))
                    pre += visfunc_layers.blender_mask_prelude(raw,filename.as_posix(),args.get("mask_edits"))
                elif args.get("mask_edits"):
                    raise ValueError("mask_edits requires the single-view image mapper.")
                script_code = pre + script_code
            elif args.get("mask_edits"):
                raise ValueError("Provide reference_image and use the single-view image mapper for mask_edits.")
        except (ValueError, TypeError, OSError, ImportError) as exc:
            return ToolResult(False, error=str(exc),meta={"execution_state":"not_started"})
        ws_root = Path(ctx.workspace).resolve()
        out_glb.parent.mkdir(parents=True, exist_ok=True)
        out_stl = out_glb.with_suffix(".stl") if args.get("stl", True) else None
        out_blend = out_glb.with_suffix(".blend") if args.get("blend", False) else None
        out_preview = out_glb.with_name(out_glb.stem + ".preview.png")
        previous = {p: _file_version(p) for p in (out_glb, out_stl, out_blend, out_preview) if p}
        kit_dir = str((Path(__file__).resolve().parent / "model3d").resolve())

        script_file = out_glb.with_name("_" + out_glb.stem + "_bpy.py")
        preamble = (
            f"import sys, os\n"
            f"sys.path.insert(0, {kit_dir!r})\n"
            f"import revon_bpy_kit\n"
            f"import revon_bpy_kit as kit\n"
            f"from revon_bpy_kit import *\n"
            f"WORKSPACE = {str(ws_root)!r}\n"
            f"OUT_GLB = {str(out_glb)!r}\n"
            f"OUT_STL = {str(out_stl) if out_stl else ''!r}\n"
            f"OUT_BLEND = {str(out_blend) if out_blend else ''!r}\n"
            f"OUT_PREVIEW = {str(out_preview)!r}\n"
            f"os.chdir(WORKSPACE)\n"
        )
        old_stamp = previous[out_preview][2] if previous[out_preview] else None
        epilogue = (
            "\n# A preview from a previous revision is not evidence for this export.\n"
            f"if not os.path.isfile(OUT_PREVIEW) or os.stat(OUT_PREVIEW).st_mtime_ns == {old_stamp!r}:\n"
            "    import revon_bpy_kit as _rk\n"
            "    _stats = _rk.render_four_views(OUT_PREVIEW)\n"
            "    print('REVON_STATS:', _stats, flush=True)\n"
        )
        _atomic_bytes(script_file, (preamble + "\n" + script_code + epilogue).encode("utf-8"))

        _fail_meta = {"execution_state": "failed", "error_code": "blender_script_error"}
        try:
            proc = subprocess.run(
                [blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script_file)],
                cwd=str(ws_root),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=180,
                creationflags=0x08000000 if _sys.platform == "win32" else 0,
            )
        except subprocess.TimeoutExpired:
            return ToolResult(False, error="Blender script timed out after 180s.", meta=_fail_meta)
        except OSError as exc:
            return ToolResult(False, error=f"Failed to launch Blender: {exc}", meta=_fail_meta)

        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "")[-1800:]
            return ToolResult(False, error=f"Blender exited with code {proc.returncode}:\n{tail}", meta=_fail_meta)

        if not out_glb.is_file() or _file_version(out_glb) == previous[out_glb]:
            return ToolResult(
                False,
                error=f"Blender finished but did not write {raw_path}. Call export_model(OUT_GLB, stl_path=OUT_STL or None, preview_path=OUT_PREVIEW) at the end of your script.",
                meta=_fail_meta,
            )

        from .model3d.validate import summary_lines
        try:
            _, report = _inspect_file(out_glb, "glb", expect, "visual",ctx.cancellation)
        except (ValueError, OSError, IndexError, KeyError, TypeError) as exc:
            return ToolResult(False, error=f"Blender wrote {raw_path}, GLB readback failed: {exc}",
                              meta={"execution_state": "failed", "error_code": "glb_readback"})
        lines = [f"wrote {out_glb.relative_to(ws_root).as_posix()} (GLB, {_size_label(out_glb.stat().st_size)})"]
        missing = []
        for extra in (out_stl, out_blend):
            if not extra:
                continue
            if extra.is_file() and _file_version(extra) != previous[extra]:
                lines.append(f"wrote {extra.relative_to(ws_root).as_posix()} ({_size_label(extra.stat().st_size)})")
            else:
                missing.append(extra.name)
                lines.append(f"missing fresh export: {extra.name}")
        if out_stl and out_stl.name not in missing:
            try:
                _, stl_report = _inspect_file(out_stl, "stl", expect, "visual",ctx.cancellation)
                delta = max(abs(x-y) for key in ("min","max")
                            for x,y in zip(stl_report["bbox"][key],report["bbox"][key]))
                report["stl_check"] = {"sha256":stl_report["sha256"],"max_bbox_error_mm":round(delta,6),
                                       "triangles":stl_report["triangles"],"passed":stl_report["passed"]}
                if delta > .01 or not stl_report["passed"]:
                    report["problems"].append(f"STL check failed, bounding box deviation {delta:.5g} mm. "
                                               + " ".join(stl_report.get("problems",[])[:2]))
                    report["passed"] = False
            except (ValueError, OSError, IndexError, KeyError, TypeError) as exc:
                report["passed"] = False
                report["problems"].append(f"Cannot validate STL: {exc}")
        preview_ready = out_preview.is_file() and _file_version(out_preview) != previous[out_preview]
        if preview_ready:
            try:
                from PIL import Image
                with Image.open(out_preview, formats=("PNG",)) as im:
                    im.verify()
            except (OSError, SyntaxError, ValueError):
                preview_ready = False
            except ImportError:
                with out_preview.open("rb") as inp:
                    preview_ready = inp.read(8) == b"\x89PNG\r\n\x1a\n"
        if preview_ready:
            sequence = ("Front | Left / Back | Right" if "REVON_REFERENCE:" in (proc.stdout or "")
                        and "views_mode='turnaround'" in script_code else "ThreeQuarter | Front / Side | Back")
            lines.append(f"preview: {out_preview.relative_to(ws_root).as_posix()} ({sequence} — inspect with view_image!)")
        else:
            missing.append(out_preview.name)
            lines.append("No fresh readable preview was produced.")
        if missing:
            report["problems"].append("Missing current exports: " + ", ".join(missing))
            report["passed"] = False
        lines.extend(summary_lines(report))
        # These are image registration diagnostics, distinct from host geometry checks.
        for line in (proc.stdout or "").splitlines():
            if line.startswith("REVON_REFERENCE:") and len(line) < 2048:
                lines.append(line)
                break
        return ToolResult(True, "\n".join(lines), meta={
            "model3d": report, "checks_passed": report.get("passed", False) and not missing,
            "model_path": out_glb.relative_to(ws_root).as_posix(),
            "preview": out_preview.relative_to(ws_root).as_posix() if preview_ready else None,
            "script": script_file.relative_to(ws_root).as_posix(),
        })

    @reg.tool(
        "model3d_build", BUILD_DESCRIPTION,
        read_only=False, trusted=True, required=("path",),
        tags=("3d", "model", "mesh", "cad", "stl", "obj", "gltf", "print", "三维", "建模", "3D打印"),
        schema={
            "spec": {"type": "object", "description": 'Use the exact current VisFunc spec, including a {"visfunc":"..."} handle if returned, '
                                                      'or a model spec {"units":"mm","model":{"op":...}}. Omit when using spec_file.'},
            "spec_file": {"type": "string", "description": "Previously saved workspace JSON model specification "
                                                           "if one already exists. Read-only measurement creates no file."},
            "path": {"type": "string", "description": "Output file in the workspace, e.g. models/plate.stl. "
                                                      "Extension picks the format: .stl .obj .glb .gltf"},
            "formats": {"type": "array", "items": {"type": "string", "enum": ["stl", "obj", "glb", "gltf"]},
                        "description": "Extra formats written next to path with the same name."},
            "expect": EXPECT_SCHEMA,
            "purpose": {"type": "string", "enum": ["print", "visual"],
                        "description": "print (default) adds bed/overhang/size checks; visual skips them."},
            "ascii_stl": {"type": "boolean", "description": "Write ASCII instead of binary STL."},
            "preview": {"type": "boolean", "description": "Write <name>.preview.png and show ASCII views "
                                                         "(default true)."},
        },
    )
    def model3d_build(args: dict[str, Any], ctx) -> ToolResult:
        from .model3d import SpecError, analyze, compile_spec, contact_sheet, decode, encode, format_for
        from .model3d.validate import UNIT_TO_MM, summary_lines

        _invalid = {"error_code": "invalid_input", "execution_state": "not_started"}
        raw_path = args.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            return ToolResult(False, error="model3d_build needs 'path', e.g. models/part.stl", meta=_invalid)
        try:
            fmt = format_for(raw_path)
        except ValueError as exc:
            return ToolResult(False, error=str(exc), meta=_invalid)
        extra = args.get("formats") or []
        if isinstance(extra, str):
            extra = [x.strip() for x in extra.split(",") if x.strip()]
        if not isinstance(extra, list) or any(x not in ("stl", "obj", "glb", "gltf") for x in extra):
            return ToolResult(False, error="formats must list any of stl, obj, glb, gltf", meta=_invalid)
        expect, bad = _expect(args)
        if bad is not None:
            return bad
        purpose = args.get("purpose", "print")
        if purpose not in ("print", "visual"):
            return ToolResult(False, error="purpose must be 'print' or 'visual'", meta=_invalid)
        raw_spec = args.get("spec")
        spec_is_empty = (
            raw_spec is None
            or (isinstance(raw_spec, dict) and not raw_spec)
            or (isinstance(raw_spec, str) and not raw_spec.strip())
        )
        if spec_is_empty and isinstance(args.get("spec_file"), str) and args["spec_file"].strip():
            try:
                sp = _workspace_path(ctx, args["spec_file"])
                if not sp.is_file():
                    return ToolResult(False, error=f"spec_file not found: {args['spec_file']}", meta=_invalid)
                if not ctx.policy.allows_read(sp):
                    raise PermissionError("Reading this spec is outside the active read scope.")
                from .secrets import read_public_bytes
                raw_spec = read_public_bytes(sp, root=ctx.workspace, limit=8*1024*1024).decode("utf-8-sig")
                spec_is_empty = False
            except (ValueError, PermissionError, OSError) as exc:
                return ToolResult(False, error=f"cannot read spec_file: {exc}", meta=_invalid)
        if spec_is_empty:
            return ToolResult(
                False,
                error="model3d_build needs the returned 'spec' or an existing 'spec_file'.",
                meta=_invalid,
            )
        parsed_raw = None
        if isinstance(raw_spec, str):
            import json as _json
            try:
                parsed_raw = _json.loads(raw_spec)
            except ValueError:
                parsed_raw = None
        elif isinstance(raw_spec, dict):
            parsed_raw = raw_spec

        smeta = None
        if isinstance(parsed_raw, dict) and isinstance(parsed_raw.get("sculpt"), dict):
            from .model3d import sculpt as _sculpt
            from .secrets import read_public_bytes
            sc = parsed_raw["sculpt"]
            try:
                raw_tex = _texture_source(ctx, sc)
                mesh, smeta = _sculpt.sculpt_from_image(
                    raw_tex,
                    float(sc.get("height_mm", 150.0)),
                    list(sc.get("regions") or []),
                    visfunc_layers._extract_subject_mask,
                    grid_res=sc.get("grid_res", 200), detail_mm=sc.get("detail_mm", 0.),
                    cancel=ctx.cancellation, texture=sc.get("texture", True), mask_edits=sc.get("mask_edits"),
                )
            except Exception as exc:
                return ToolResult(
                    False,
                    error=f"sculpt build failed: {exc}",
                    meta={"error_code": "sculpt_error", "execution_state": "not_started"},
                )
            meta = {"units": "mm", "nodes": len(sc.get("regions") or []) + 1, "parts": []}
            units = "mm"
            mm = UNIT_TO_MM[units]
            # Validate topology on the welded STL round-trip (front/back share seam positions)
            report = analyze(decode(encode(mesh, "stl"), "stl"), units=units, expect=expect, purpose=purpose)
        else:
            try:
                mesh, meta = compile_spec(raw_spec)
            except SpecError as exc:
                return ToolResult(False, error=f"spec error — {exc}\nNothing was written; fix the spec and call again.",
                                  meta={"error_code": "spec_error", "execution_state": "not_started"})
            units = meta["units"]
            mm = UNIT_TO_MM[units]
            report = analyze(mesh, units=units, expect=expect, purpose=purpose)
            tex_ref = meta.get("texture_image")
            uv_map = meta.get("uv_map")
            if isinstance(tex_ref, str) and isinstance(uv_map, dict):
                try:
                    raw_tex = _texture_source(ctx, parsed_raw)
                    visfunc_layers.apply_front_texture(mesh, raw_tex, uv_map)
                except (ValueError, OSError, PermissionError) as exc:
                    return ToolResult(False, error=f"texture failed: {exc}", meta=_invalid)

        try:
            out = _workspace_path(ctx, raw_path)
        except (ValueError, PermissionError) as exc:
            return ToolResult(False, error=str(exc), meta=_invalid)
        targets = [(out, fmt)]
        for other in dict.fromkeys(extra):
            if other != fmt:
                targets.append((out.with_suffix("." + other), other))
        written = []
        stem = out.stem
        for target, kind in targets:
            data = encode(mesh, kind, mm_per_unit=mm, ascii_stl=bool(args.get("ascii_stl")), name=stem, front=meta.get("front_surface"))
            _atomic_bytes(target, data)
            # prove the file round-trips: re-read from disk, compare the face count
            persisted = target.read_bytes()
            back = decode(persisted, kind)
            same = len(back.triangles) == len(mesh.triangles)
            readback = {}
            if same and kind in ("glb", "gltf", "stl") and units == "mm" and expect:
                checked = analyze(back, units="mm", expect=expect, purpose=purpose)
                readback["reread_checks_passed"] = checked["passed"]
                readback["reread_geometry"] = dict(size_mm=checked.get("bbox",{}).get("size"),
                    through_holes=checked.get("through_holes"), shells=checked.get("shells"),
                    watertight=checked.get("watertight"))
            written.append({"path": target.relative_to(Path(ctx.workspace).resolve()).as_posix(),
                            "format": kind, "bytes": len(data), "reread_ok": same and persisted == data,
                            "sha256": sha256(persisted).hexdigest(),
                            **({"stl_geometry_sha256": sha256(persisted[80:]).hexdigest()}
                               if kind == "stl" and not args.get("ascii_stl") else {}),
                            "reread_triangles": len(back.triangles), **readback})
        preview_path = None
        if args.get("preview", True) is not False and mesh.triangles:
            png = out.with_name(stem + ".preview.png")
            preview_res = 512 if smeta else (384 if (mesh.texture_png or mesh.colors) else 256)
            _atomic_bytes(png, contact_sheet(mesh, preview_res, show_back=bool(smeta), front=meta.get("front_surface")))
            preview_path = png.relative_to(Path(ctx.workspace).resolve()).as_posix()

        unit_note = {"stl": "mm", "obj": "mm", "glb": "metres, Y up", "gltf": "metres, Y up"}
        lines = []
        if smeta:
            m = smeta["outline_check"]
            lines.append(f"mesh vs {smeta['mask_method']} mask: IoU {m['iou']:.2%}, "
                         f"edge p95 {m['boundary_p95_px']} px, largest gap at {m['largest_gap']['source_xy']} px")
            if smeta["skipped_regions"]:
                lines.append("Regions too small or outside the foreground: " + ", ".join(smeta["skipped_regions"]))
            lines.append("Front relief is estimated from contrast. Back and depth are inferred.")
        if not report.get("passed"):
            lines.append("CHECKS FAILED — the file was written, but fix the problems below and call "
                         "model3d_build again with the same path.")
        for row in written:
            label = "binary STL" if row["format"] == "stl" and not args.get("ascii_stl") else row["format"].upper()
            proof = (f"re-read ok, {row['reread_triangles']} triangles" if row["reread_ok"]
                     else f"RE-READ MISMATCH ({row['reread_triangles']} triangles)")
            lines.append(f"wrote {row['path']} ({label}, {unit_note[row['format']]}, "
                         f"{_size_label(row['bytes'])}; {proof})")
        if preview_path:
            layout = "iso | front / right | back" if smeta else "iso | front / top | right"
            lines.append(f"preview: {preview_path} ({layout})")
        lines += summary_lines(report)
        for gear in meta.get("gears", []):
            lines.append(f"gear: {gear['teeth']} teeth, module {gear['module']}, pitch diameter "
                         f"{gear['pitch_diameter']}, outer diameter {gear['outer_diameter']}, "
                         f"root diameter {gear['root_diameter']}")
        for part in meta.get("parts", [])[:12]:
            lines.append(f"part {part['name']}: min {part['min']} max {part['max']}")
        if args.get("preview", True) is not False and report.get("bbox"):
            lines += _views(mesh, units, report["bbox"]["size"])
        slim = {k: v for k, v in report.items() if k not in ("hints",)}
        return ToolResult(True, "\n".join(lines), meta={
            "model3d": slim, "files": written, "preview": preview_path,
            "checks_passed": bool(report.get("passed")) and all(
                entry["reread_ok"] and entry.get("reread_checks_passed", True) for entry in written),
            "spec_nodes": meta["nodes"], **({"reference": smeta} if smeta else {})})

    @reg.tool(
        "model3d_inspect",
        "Check an existing 3D model file (.stl/.obj/.glb/.gltf) in the workspace: size in mm, triangle count, "
        "watertight/manifold/orientation, through-holes, volume, printability and ASCII top/front views. "
        "Pass expect (size, through_holes, ...) to compare with the requested dimensions. "
        "Optional reference projects the on-disk geometry onto the source pixels. "
        "Use view=top for flat extrusions. Use reference={path,turnaround} for the four actual projections. "
        "To locate detached parts use expect={contact_groups:1}; reports gap distances and contact coordinates in mm. "
        "Interior depth range does not prove a texture match.",
        # deferred: only needed for files the user brings; model3d_build already checks its own output.
        # tool_search "3d" / "stl" / "inspect" surfaces it.
        read_only=True, trusted=True, deferred=True, required=("path",),
        tags=("3d", "model", "mesh", "stl", "obj", "gltf", "validate", "inspect", "三维", "模型检查", "原图对照", "还原度"),
        schema={
            "path": {"type": "string", "description": "Model file in the workspace."},
            "expect": EXPECT_SCHEMA,
            "purpose": {"type": "string", "enum": ["print", "visual"]},
            "views": {"type": "boolean", "description": "Include ASCII top/front views (default true)."},
            "reference": {"type":"object", "required":["path"], "additionalProperties":False,
                          "description":"Optional image comparison. Supply mm_per_pixel for calibrated size. "
                          "Otherwise only shape is compared, using a single scale fitted to height.",
                          "properties":{
                              "path":visfunc_layers.FIELDS["path"],
                              "turnaround":turnaround.SHEET_SCHEMA,
                              "view":{"type":"string","enum":["front","back","top","right","left"]},
                              "foreground":{"type":"string","enum":["subject","auto","alpha","dark","light"],
                                            "description":"subject for pictures (default), auto for CAD."},
                              "mask_edits":visfunc_layers.FIELDS["mask_edits"],
                              "mm_per_pixel":{"type":"number","minimum":1e-7},
                              "origin_px":{"type":"array","items":{"type":"number"},"minItems":2,"maxItems":2,
                                           "description":"Image pixel position of world origin if known. Otherwise centred."},
                              "detail_boxes_px":{"type":"array","maxItems":12,
                                                 "items":{**visfunc_layers.FIELDS["focus_xyxy"],
                                                          "description":"Original pixel region [left,top,right,bottom]."}},
                              "min_iou":{"type":"number","minimum":0,"maximum":1},
                              "max_p95_px":{"type":"number","minimum":0}
                          }},
        },
    )
    def model3d_inspect(args: dict[str, Any], ctx) -> ToolResult:
        from .model3d import format_for
        from .model3d.validate import summary_lines

        raw_path = args.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            return ToolResult(False, error="model3d_inspect needs 'path'")
        try:
            fmt = format_for(raw_path)
            path = _workspace_path(ctx, raw_path)
            if not ctx.policy.allows_read(path):
                raise PermissionError("Model is outside the active read scope.")
        except (ValueError, PermissionError) as exc:
            return ToolResult(False, error=str(exc))
        if not path.is_file():
            return ToolResult(False, error=f"not a file: {raw_path}")
        expect, bad = _expect(args)
        if bad is not None:
            return bad
        purpose = args.get("purpose", "print")
        if purpose not in ("print", "visual"):
            return ToolResult(False, error="purpose must be 'print' or 'visual'")
        try:
            mesh, report = _inspect_file(path, fmt, expect, purpose,ctx.cancellation)
        except (ValueError, KeyError, IndexError, TypeError, OSError) as exc:
            return ToolResult(False, error=f"cannot parse {raw_path} as {fmt}: {exc}")
        comparison_lines = []
        if "reference" in args:
            import json
            from .model3d.reference_metrics import measure_readback
            opts = args["reference"]
            if not isinstance(opts, dict) or not isinstance(opts.get("path"), str):
                return ToolResult(False, error="reference.path must be an image path.")
            try:
                source = dict(texture_image=opts["path"])
                if "_source" in args:
                    attachment = args["_source"]
                    if not isinstance(attachment, dict) or not opts["path"].startswith("attached/"+str(attachment.get("source_sha256"))+"."):
                        raise ValueError("Reference does not match this attachment.")
                    source.update(reference_base64=attachment["reference_base64"],
                                  source_sha256=attachment["source_sha256"])
                proof = measure_readback(mesh, _texture_source(ctx, source), opts, ctx.cancellation)
            except (ValueError, TypeError, ImportError, KeyError, OSError) as exc:
                return ToolResult(False, error=f"Reference comparison failed: {exc}")
            report["reference"] = proof
            report["problems"].extend(proof["issues"])
            report["passed"] = report["passed"] and not proof["issues"]
            comparison_lines = [
                "Readback vs reference silhouette, texture and hidden surfaces unverified.",
                json.dumps(proof, ensure_ascii=False, separators=(",",":"))]
        lines = [f"{raw_path}: {fmt} (read as mm, Z up)"] + summary_lines(report) + comparison_lines
        if args.get("views", True) is not False and report.get("bbox"):
            lines += _views(mesh, "mm", report["bbox"]["size"])
        return ToolResult(True, "\n".join(lines), meta={
            "model3d": {k: v for k, v in report.items() if k != "hints"},
            "checks_passed": bool(report.get("passed"))})
