import bpy
import bmesh
import math
import os
from mathutils import Matrix, Vector

OUT_DIR = "/workspace/assets/models"
os.makedirs(OUT_DIR, exist_ok=True)


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def make_mat(
    name,
    color,
    metallic=0.1,
    roughness=0.45,
    coat=0.0,
    coat_roughness=0.08,
    emission=None,
    emission_strength=0.0,
):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*color, 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    if coat > 0.0 and "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = coat
    if coat > 0.0 and "Coat Roughness" in bsdf.inputs:
        bsdf.inputs["Coat Roughness"].default_value = coat_roughness
    if emission is not None and emission_strength > 0.0:
        if "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = (*emission, 1.0)
        if "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = emission_strength
    return mat


def add_uv_box(obj):
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.cube_project(cube_size=1.0)
    bpy.ops.object.mode_set(mode="OBJECT")
    obj.select_set(False)


def bake_vertex_colors(obj, base_col=(1.0, 1.0, 1.0), ao_min=0.78):
    mesh = obj.data
    if not mesh.color_attributes:
        mesh.color_attributes.new(name="Color", type="BYTE_COLOR", domain="CORNER")
    col_attr = mesh.color_attributes.active_color
    zs = [v.co.z for v in mesh.vertices]
    zmin = min(zs) if zs else 0.0
    zmax = max(zs) if zs else 1.0
    span = max(zmax - zmin, 0.001)
    for poly in mesh.polygons:
        for loop_idx in poly.loop_indices:
            v = mesh.vertices[mesh.loops[loop_idx].vertex_index]
            ao = ao_min + (1.0 - ao_min) * ((v.co.z - zmin) / span)
            col_attr.data[loop_idx].color = (
                min(1.0, base_col[0] * ao),
                min(1.0, base_col[1] * ao),
                min(1.0, base_col[2] * ao),
                1.0,
            )


def set_smooth_shading(obj, smooth=True):
    mesh = obj.data
    for poly in mesh.polygons:
        poly.use_smooth = smooth


def create_mesh_obj(
    name,
    bm,
    mat,
    loc=(0, 0, 0),
    rot=(0, 0, 0),
    smooth=True,
    bevel_width=0.0,
    bevel_segs=2,
):
    if bevel_width > 0.0:
        bmesh.ops.bevel(
            bm,
            geom=list(bm.edges),
            offset=bevel_width,
            segments=bevel_segs,
            profile=0.5,
            affect="EDGES",
            clamp_overlap=True,
        )
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.normal_update()
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    obj.location = loc
    obj.rotation_euler = rot
    if mat:
        obj.data.materials.append(mat)
    set_smooth_shading(obj, smooth)
    add_uv_box(obj)
    bake_vertex_colors(obj)
    return obj


def build_loft_mesh(name, profiles_fn, mat, smooth=True, subsurf_levels=0):
    """Build a closed lofted mesh from a list of rings (each ring = list of (x,y,z))."""
    bm = bmesh.new()
    rings_pts = profiles_fn()
    rings = []
    for pts in rings_pts:
        rings.append([bm.verts.new(p) for p in pts])
    n = len(rings[0])
    for i in range(len(rings) - 1):
        rA, rB = rings[i], rings[i + 1]
        for j in range(n):
            jn = (j + 1) % n
            bm.faces.new((rA[j], rA[jn], rB[jn], rB[j]))
    bm.faces.new(rings[0][::-1])
    bm.faces.new(rings[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    obj = create_mesh_obj(name, bm, mat, smooth=smooth)
    if subsurf_levels > 0:
        mod = obj.modifiers.new(name="Subsurf", type="SUBSURF")
        mod.levels = subsurf_levels
        mod.render_levels = subsurf_levels
        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)
        bpy.ops.object.modifier_apply(modifier="Subsurf")
        obj.select_set(False)
        set_smooth_shading(obj, True)
        add_uv_box(obj)
        bake_vertex_colors(obj)
    return obj


def make_detailed_wheel(
    name,
    radius,
    width,
    tire_mat,
    rim_mat,
    disc_mat,
    caliper_mat,
    loc,
    spokes=5,
):
    """High-detail realistic sports car wheel with rounded tire, alloy twin-spokes, hub, brake disc & caliper."""
    pivot = bpy.data.objects.new(name, None)
    bpy.context.collection.objects.link(pivot)
    pivot.location = loc

    # 1. Sculpted Tire with beveled tread shoulder
    bm = bmesh.new()
    bmesh.ops.create_cone(
        bm,
        cap_ends=True,
        cap_tris=False,
        segments=28,
        radius1=radius,
        radius2=radius,
        depth=width,
    )
    bmesh.ops.rotate(bm, verts=bm.verts, cent=(0, 0, 0), matrix=Matrix.Rotation(math.pi / 2, 3, "Y"))
    tire = create_mesh_obj(
        name + "_tire", bm, tire_mat, smooth=True, bevel_width=min(0.048, width * 0.17), bevel_segs=2
    )
    tire.parent = pivot

    # 2. Ventilated Brake Disc Rotor inside rim
    bm_r = bmesh.new()
    bmesh.ops.create_cone(
        bm_r,
        cap_ends=True,
        cap_tris=False,
        segments=24,
        radius1=radius * 0.64,
        radius2=radius * 0.64,
        depth=width * 0.84,
    )
    bmesh.ops.rotate(bm_r, verts=bm_r.verts, cent=(0, 0, 0), matrix=Matrix.Rotation(math.pi / 2, 3, "Y"))
    rim_barrel = create_mesh_obj(name + "_rim_barrel", bm_r, disc_mat, smooth=True)
    rim_barrel.parent = pivot

    # 3. Painted Performance Brake Caliper (visible behind outer spokes)
    side_sign = -1.0 if loc[0] < 0 else 1.0
    face_x = side_sign * (width * 0.48)
    bm_cal = bmesh.new()
    bmesh.ops.create_cube(bm_cal, size=1.0)
    bmesh.ops.scale(bm_cal, vec=(0.055, radius * 0.24, radius * 0.34), verts=bm_cal.verts)
    bmesh.ops.translate(
        bm_cal,
        vec=(face_x - side_sign * 0.055, -radius * 0.36, radius * 0.08),
        verts=bm_cal.verts,
    )
    cal = create_mesh_obj(name + "_caliper", bm_cal, caliper_mat, smooth=True, bevel_width=0.01)
    cal.parent = pivot

    # 4. Multi-Spoke Alloy Rim Face with deep dish ring and center lug hub
    bm_sp = bmesh.new()
    hub = bmesh.ops.create_cone(
        bm_sp,
        cap_ends=True,
        cap_tris=False,
        segments=14,
        radius1=radius * 0.19,
        radius2=radius * 0.16,
        depth=0.055,
    )
    bmesh.ops.rotate(bm_sp, verts=hub["verts"], cent=(0, 0, 0), matrix=Matrix.Rotation(math.pi / 2, 3, "Y"))
    bmesh.ops.translate(bm_sp, verts=hub["verts"], vec=(face_x, 0, 0))

    ring_segs = 26
    r_out = radius * 0.71
    r_in = radius * 0.61
    for i in range(ring_segs):
        a0 = (i / ring_segs) * math.tau
        a1 = ((i + 1) / ring_segs) * math.tau
        v0 = bm_sp.verts.new((face_x - side_sign * 0.025, math.cos(a0) * r_in, math.sin(a0) * r_in))
        v1 = bm_sp.verts.new((face_x + side_sign * 0.025, math.cos(a0) * r_out, math.sin(a0) * r_out))
        v2 = bm_sp.verts.new((face_x + side_sign * 0.025, math.cos(a1) * r_out, math.sin(a1) * r_out))
        v3 = bm_sp.verts.new((face_x - side_sign * 0.025, math.cos(a1) * r_in, math.sin(a1) * r_in))
        bm_sp.faces.new((v0, v1, v2, v3))

    for k in range(spokes):
        ang = (k / spokes) * math.tau
        for off in (-0.115, 0.115):
            a = ang + off
            sp = bmesh.ops.create_cube(bm_sp, size=1.0)
            bmesh.ops.scale(bm_sp, vec=(0.036, 0.038, radius * 0.56), verts=sp["verts"])
            bmesh.ops.translate(bm_sp, vec=(0, 0, radius * 0.37), verts=sp["verts"])
            bmesh.ops.rotate(bm_sp, verts=sp["verts"], cent=(0, 0, 0), matrix=Matrix.Rotation(a, 3, "X"))
            bmesh.ops.translate(bm_sp, verts=sp["verts"], vec=(face_x, 0, 0))

    rim = create_mesh_obj(name + "_rim", bm_sp, rim_mat, smooth=True)
    rim.parent = pivot
    return pivot


def ground_scene():
    min_z = 1e9
    for obj in bpy.context.scene.objects:
        if obj.type == "MESH":
            for corner in obj.bound_box:
                wc = obj.matrix_world @ Vector(corner)
                if wc.z < min_z:
                    min_z = wc.z
    if min_z < 1e8 and abs(min_z) > 1e-4:
        for obj in bpy.context.scene.objects:
            if obj.parent is None:
                obj.location.z -= min_z


def export_glb(filename):
    path = os.path.join(OUT_DIR, filename)
    bpy.ops.export_scene.gltf(
        filepath=path,
        export_format="GLB",
        export_lights=False,
        export_cameras=False,
        export_image_format="WEBP",
        export_image_quality=85,
        export_vertex_color="ACTIVE",
    )
    print("Exported:", path)


def build_supercar():
    """Ultra-sleek real-world mid-engine sports car with aerodynamic intakes, pillars, mirrors, spoiler & alloy rims."""
    clear_scene()
    body_mat = make_mat("CarPaint", (0.86, 0.07, 0.08), metallic=0.78, roughness=0.12, coat=1.0, coat_roughness=0.04)
    dark_mat = make_mat("CarbonTrim", (0.05, 0.06, 0.08), metallic=0.38, roughness=0.28)
    chrome_mat = make_mat("ChromeTrim", (0.90, 0.92, 0.96), metallic=0.96, roughness=0.10)
    glass_mat = make_mat("CockpitGlass", (0.02, 0.05, 0.10), metallic=0.92, roughness=0.03, coat=1.0, coat_roughness=0.02)
    tire_mat = make_mat("TireRubber", (0.04, 0.04, 0.05), metallic=0.0, roughness=0.86)
    rim_mat = make_mat("AlloyRim", (0.88, 0.90, 0.94), metallic=0.94, roughness=0.14)
    disc_mat = make_mat("BrakeDisc", (0.28, 0.30, 0.34), metallic=0.82, roughness=0.30)
    caliper_mat = make_mat("BrakeCaliper", (0.92, 0.14, 0.08), metallic=0.45, roughness=0.25)
    head_mat = make_mat("HeadlightLED", (0.95, 0.98, 1.0), metallic=0.1, roughness=0.06, emission=(0.88, 0.96, 1.0), emission_strength=4.2)
    drl_mat = make_mat("DRLStrip", (0.85, 0.95, 1.0), metallic=0.1, roughness=0.08, emission=(0.75, 0.92, 1.0), emission_strength=3.6)
    tail_mat = make_mat("TaillightLED", (1.0, 0.04, 0.04), metallic=0.1, roughness=0.10, emission=(1.0, 0.06, 0.04), emission_strength=3.6)
    underglow_mat = make_mat("RearDiffuserGlow", (0.12, 0.62, 1.0), metallic=0.1, roughness=0.18, emission=(0.15, 0.68, 1.0), emission_strength=2.2)
    plate_mat = make_mat("LicensePlate", (0.94, 0.96, 0.98), metallic=0.1, roughness=0.28)

    # 1. Sculpted low-slung wide-body sports car chassis (11 cross-sections)
    def supercar_body_rings():
        specs = [
            (-2.34, 0.72, 0.86, 0.76, 0.25, 0.45, 0.68),  # rear bumper fascia
            (-2.12, 0.90, 1.02, 0.90, 0.20, 0.56, 0.82),  # rear decklid
            (-1.54, 0.96, 1.08, 0.95, 0.16, 0.60, 0.92),  # muscular rear haunch
            (-0.92, 0.90, 0.98, 0.88, 0.15, 0.56, 0.88),  # sculpted waist / side intake
            (-0.15, 0.89, 0.96, 0.86, 0.15, 0.54, 0.84),  # door line
            (0.68,  0.91, 0.99, 0.87, 0.15, 0.52, 0.80),  # front fender crest
            (1.38,  0.94, 1.03, 0.86, 0.15, 0.50, 0.73),  # front wheel arch peak
            (1.88,  0.86, 0.94, 0.78, 0.15, 0.43, 0.56),  # sculpted hood slope
            (2.18,  0.76, 0.84, 0.68, 0.16, 0.36, 0.45),  # aggressive front bumper
            (2.36,  0.62, 0.70, 0.54, 0.18, 0.30, 0.37),  # front aero nose
        ]
        rings = []
        for y, wb, wm, wt, zb, zm, zt in specs:
            rings.append([
                (-wb, y, zb),
                (0.0, y, zb - 0.02),
                (wb, y, zb),
                (wm, y, zm),
                (wt, y, zt),
                (0.0, y, zt + 0.03),
                (-wt, y, zt),
                (-wm, y, zm),
            ])
        return rings

    build_loft_mesh("BodyChassis", supercar_body_rings, body_mat, smooth=True, subsurf_levels=1)

    # 2. Teardrop tinted glass greenhouse (windshield, side windows, rear glass)
    def canopy_rings():
        specs = [
            (-1.72, 0.64, 0.50, 0.84, 0.96),
            (-1.05, 0.75, 0.61, 0.86, 1.18),
            (-0.35, 0.77, 0.64, 0.85, 1.25),
            (0.32,  0.74, 0.60, 0.82, 1.22),
            (0.96,  0.67, 0.50, 0.74, 0.96),
            (1.32,  0.56, 0.40, 0.69, 0.77),
        ]
        rings = []
        for y, wb, wt, zb, zt in specs:
            rings.append([
                (-wb, y, zb),
                (wb, y, zb),
                (wt, y, zt),
                (0.0, y, zt + 0.03),
                (-wt, y, zt),
            ])
        return rings

    build_loft_mesh("CabinGlass", canopy_rings, glass_mat, smooth=True, subsurf_levels=1)

    # Painted Roof Panel + A-Pillars + Rear Engine Louvers
    bm_roof = bmesh.new()
    bmesh.ops.create_cube(bm_roof, size=1.0)
    bmesh.ops.scale(bm_roof, vec=(1.08, 0.96, 0.055), verts=bm_roof.verts)
    create_mesh_obj("RoofPanel", bm_roof, body_mat, loc=(0, -0.08, 1.24), bevel_width=0.022, bevel_segs=2)

    for sx in (-0.61, 0.61):
        bm_ap = bmesh.new()
        bmesh.ops.create_cube(bm_ap, size=1.0)
        bmesh.ops.scale(bm_ap, vec=(0.06, 0.78, 0.055), verts=bm_ap.verts)
        create_mesh_obj(
            f"APillar_{'L' if sx < 0 else 'R'}",
            bm_ap,
            dark_mat,
            loc=(sx, 0.72, 1.03),
            rot=(-0.54, 0, 0.08 if sx < 0 else -0.08),
            bevel_width=0.012,
        )

    # Rear engine cover carbon louvers
    for k in range(3):
        bm_lv = bmesh.new()
        bmesh.ops.create_cube(bm_lv, size=1.0)
        bmesh.ops.scale(bm_lv, vec=(0.76 - k * 0.06, 0.09, 0.03), verts=bm_lv.verts)
        create_mesh_obj(f"EngineLouver_{k}", bm_lv, dark_mat, loc=(0, -1.25 - k * 0.22, 1.03 - k * 0.06), rot=(0.18, 0, 0))

    # Hood aero vent
    bm_hv = bmesh.new()
    bmesh.ops.create_cube(bm_hv, size=1.0)
    bmesh.ops.scale(bm_hv, vec=(0.56, 0.34, 0.03), verts=bm_hv.verts)
    create_mesh_obj("HoodVent", bm_hv, dark_mat, loc=(0, 1.54, 0.70), rot=(0.24, 0, 0), bevel_width=0.01)

    # Side air intake scoops behind doors
    for sx in (-0.98, 0.98):
        bm_in = bmesh.new()
        bmesh.ops.create_cube(bm_in, size=1.0)
        bmesh.ops.scale(bm_in, vec=(0.09, 0.56, 0.32), verts=bm_in.verts)
        create_mesh_obj(f"SideIntake_{'L' if sx < 0 else 'R'}", bm_in, dark_mat, loc=(sx, -0.82, 0.56), bevel_width=0.02)

    # 3. Wheel Arch Flares
    for sx, sy in [(-0.99, 1.38), (0.99, 1.38), (-1.01, -1.36), (1.01, -1.36)]:
        bm_a = bmesh.new()
        segs = 14
        r_in, r_out = 0.41, 0.47
        for i in range(segs):
            a0 = (i / segs) * math.pi
            a1 = ((i + 1) / segs) * math.pi
            x0 = sx - 0.04 if sx > 0 else sx + 0.04
            x1 = sx + 0.04 if sx > 0 else sx - 0.04
            v0 = bm_a.verts.new((x0, sy + math.cos(a0) * r_in, 0.36 + math.sin(a0) * r_in))
            v1 = bm_a.verts.new((x1, sy + math.cos(a0) * r_out, 0.36 + math.sin(a0) * r_out))
            v2 = bm_a.verts.new((x1, sy + math.cos(a1) * r_out, 0.36 + math.sin(a1) * r_out))
            v3 = bm_a.verts.new((x0, sy + math.cos(a1) * r_in, 0.36 + math.sin(a1) * r_in))
            bm_a.faces.new((v0, v1, v2, v3))
        create_mesh_obj(f"Arch_{'L' if sx < 0 else 'R'}_{'F' if sy > 0 else 'R'}", bm_a, dark_mat)

    # 4. Carbon Side Skirts, Front Splitter & Aggressive Front Grille
    for sx in (-0.95, 0.95):
        bm_sk = bmesh.new()
        bmesh.ops.create_cube(bm_sk, size=1.0)
        bmesh.ops.scale(bm_sk, vec=(0.14, 1.88, 0.08), verts=bm_sk.verts)
        create_mesh_obj(f"SideSkirt_{'L' if sx < 0 else 'R'}", bm_sk, dark_mat, loc=(sx, 0.0, 0.16), bevel_width=0.02)

    bm_sp = bmesh.new()
    bmesh.ops.create_cube(bm_sp, size=1.0)
    bmesh.ops.scale(bm_sp, vec=(1.76, 0.38, 0.05), verts=bm_sp.verts)
    create_mesh_obj("FrontSplitter", bm_sp, dark_mat, loc=(0, 2.24, 0.15), bevel_width=0.015)

    bm_gr = bmesh.new()
    bmesh.ops.create_cube(bm_gr, size=1.0)
    bmesh.ops.scale(bm_gr, vec=(1.42, 0.14, 0.20), verts=bm_gr.verts)
    create_mesh_obj("FrontGrille", bm_gr, dark_mat, loc=(0, 2.28, 0.28), bevel_width=0.02)

    # 5. Sculpted GT Rear Wing Spoiler with Endplates & Swan-Neck Struts
    bm_w = bmesh.new()
    bmesh.ops.create_cube(bm_w, size=1.0)
    bmesh.ops.scale(bm_w, vec=(2.02, 0.32, 0.048), verts=bm_w.verts)
    create_mesh_obj("RearSpoilerWing", bm_w, dark_mat, loc=(0, -2.08, 1.09), rot=(-0.09, 0, 0), bevel_width=0.016)

    for sx in (-1.01, 1.01):
        bm_ep = bmesh.new()
        bmesh.ops.create_cube(bm_ep, size=1.0)
        bmesh.ops.scale(bm_ep, vec=(0.045, 0.38, 0.20), verts=bm_ep.verts)
        create_mesh_obj(f"SpoilerEnd_{'L' if sx < 0 else 'R'}", bm_ep, body_mat, loc=(sx, -2.08, 1.08), bevel_width=0.012)

    for sx in (-0.50, 0.50):
        bm_s = bmesh.new()
        bmesh.ops.create_cube(bm_s, size=1.0)
        bmesh.ops.scale(bm_s, vec=(0.05, 0.18, 0.30), verts=bm_s.verts)
        create_mesh_obj(f"SpoilerStrut_{'L' if sx < 0 else 'R'}", bm_s, dark_mat, loc=(sx, -2.04, 0.92))

    # 6. Rear Diffuser with Vertical Fins, Quad Chrome Exhaust Tips & License Plate
    bm_d = bmesh.new()
    bmesh.ops.create_cube(bm_d, size=1.0)
    bmesh.ops.scale(bm_d, vec=(1.64, 0.24, 0.24), verts=bm_d.verts)
    create_mesh_obj("RearDiffuser", bm_d, dark_mat, loc=(0, -2.24, 0.28), bevel_width=0.02)

    for fx in (-0.42, -0.14, 0.14, 0.42):
        bm_fin = bmesh.new()
        bmesh.ops.create_cube(bm_fin, size=1.0)
        bmesh.ops.scale(bm_fin, vec=(0.03, 0.22, 0.18), verts=bm_fin.verts)
        create_mesh_obj(f"DiffuserFin_{fx:.2f}", bm_fin, dark_mat, loc=(fx, -2.30, 0.22))

    for ex in (-0.58, -0.42, 0.42, 0.58):
        bm_ex = bmesh.new()
        bmesh.ops.create_cone(bm_ex, cap_ends=True, cap_tris=False, segments=14, radius1=0.058, radius2=0.058, depth=0.18)
        bmesh.ops.rotate(bm_ex, verts=bm_ex.verts, cent=(0, 0, 0), matrix=Matrix.Rotation(math.pi / 2, 3, "X"))
        create_mesh_obj(f"Exhaust_{ex:.2f}", bm_ex, chrome_mat, loc=(ex, -2.34, 0.29))

    bm_g = bmesh.new()
    bmesh.ops.create_cube(bm_g, size=1.0)
    bmesh.ops.scale(bm_g, vec=(0.48, 0.05, 0.05), verts=bm_g.verts)
    create_mesh_obj("RearBlueGlow", bm_g, underglow_mat, loc=(0, -2.33, 0.22))

    bm_p = bmesh.new()
    bmesh.ops.create_cube(bm_p, size=1.0)
    bmesh.ops.scale(bm_p, vec=(0.52, 0.03, 0.13), verts=bm_p.verts)
    create_mesh_obj("LicensePlateRear", bm_p, plate_mat, loc=(0, -2.34, 0.48))

    # 7. Sleek Angular LED Headlights, DRL Strips & Wrap-Around Taillights
    for sx in (-0.65, 0.65):
        bm_h = bmesh.new()
        bmesh.ops.create_cube(bm_h, size=1.0)
        bmesh.ops.scale(bm_h, vec=(0.48, 0.24, 0.085), verts=bm_h.verts)
        create_mesh_obj(
            f"Headlight_{'L' if sx < 0 else 'R'}",
            bm_h,
            head_mat,
            loc=(sx, 2.10, 0.48),
            rot=(0.16, 0, -0.20 if sx < 0 else 0.20),
            bevel_width=0.02,
        )
        bm_drl = bmesh.new()
        bmesh.ops.create_cube(bm_drl, size=1.0)
        bmesh.ops.scale(bm_drl, vec=(0.42, 0.08, 0.03), verts=bm_drl.verts)
        create_mesh_obj(
            f"DRL_{'L' if sx < 0 else 'R'}",
            bm_drl,
            drl_mat,
            loc=(sx * 0.96, 2.24, 0.36),
            rot=(0, 0, -0.18 if sx < 0 else 0.18),
        )

    for sx in (-0.68, 0.68):
        bm_t = bmesh.new()
        bmesh.ops.create_cube(bm_t, size=1.0)
        bmesh.ops.scale(bm_t, vec=(0.58, 0.10, 0.10), verts=bm_t.verts)
        create_mesh_obj(
            f"Taillight_{'L' if sx < 0 else 'R'}",
            bm_t,
            tail_mat,
            loc=(sx, -2.29, 0.67),
            bevel_width=0.02,
        )
    bm_tb = bmesh.new()
    bmesh.ops.create_cube(bm_tb, size=1.0)
    bmesh.ops.scale(bm_tb, vec=(0.80, 0.06, 0.048), verts=bm_tb.verts)
    create_mesh_obj("TaillightBar", bm_tb, tail_mat, loc=(0, -2.31, 0.67))

    # 8. Aerodynamic Side Mirrors with Stalks & Reflective Glass
    for sx in (-1.04, 1.04):
        bm_st = bmesh.new()
        bmesh.ops.create_cube(bm_st, size=1.0)
        bmesh.ops.scale(bm_st, vec=(0.14, 0.06, 0.045), verts=bm_st.verts)
        create_mesh_obj(
            f"MirrorStalk_{'L' if sx < 0 else 'R'}",
            bm_st,
            dark_mat,
            loc=(sx * 0.89, 0.44, 0.86),
            rot=(0, 0.25 if sx < 0 else -0.25, 0),
        )
        bm_m = bmesh.new()
        bmesh.ops.create_cube(bm_m, size=1.0)
        bmesh.ops.scale(bm_m, vec=(0.24, 0.14, 0.09), verts=bm_m.verts)
        create_mesh_obj(
            f"Mirror_{'L' if sx < 0 else 'R'}",
            bm_m,
            body_mat,
            loc=(sx, 0.42, 0.91),
            rot=(0, 0, 0.16 if sx < 0 else -0.16),
            bevel_width=0.028,
        )

    # 9. Detailed 5-Twin-Spoke Alloy Wheels with Red Brake Calipers
    w_r = 0.37
    w_w = 0.30
    make_detailed_wheel("Wheel_FL", w_r, w_w, tire_mat, rim_mat, disc_mat, caliper_mat, (-0.96, 1.38, w_r), spokes=5)
    make_detailed_wheel("Wheel_FR", w_r, w_w, tire_mat, rim_mat, disc_mat, caliper_mat, (0.96, 1.38, w_r), spokes=5)
    make_detailed_wheel("Wheel_RL", w_r, w_w, tire_mat, rim_mat, disc_mat, caliper_mat, (-0.98, -1.36, w_r), spokes=5)
    make_detailed_wheel("Wheel_RR", w_r, w_w, tire_mat, rim_mat, disc_mat, caliper_mat, (0.98, -1.36, w_r), spokes=5)

    ground_scene()
    export_glb("supercar.glb")


def build_suv():
    clear_scene()
    body_mat = make_mat("SuvPaint", (0.12, 0.26, 0.62), metallic=0.66, roughness=0.18, coat=0.95, coat_roughness=0.06)
    dark_mat = make_mat("SuvTrim", (0.07, 0.08, 0.10), metallic=0.25, roughness=0.45)
    chrome_mat = make_mat("SuvChrome", (0.88, 0.90, 0.94), metallic=0.94, roughness=0.14)
    glass_mat = make_mat("SuvGlass", (0.03, 0.06, 0.10), metallic=0.90, roughness=0.04, coat=1.0, coat_roughness=0.02)
    tire_mat = make_mat("SuvTire", (0.05, 0.05, 0.06), metallic=0.0, roughness=0.88)
    rim_mat = make_mat("SuvRim", (0.84, 0.86, 0.90), metallic=0.92, roughness=0.18)
    disc_mat = make_mat("SuvDisc", (0.26, 0.28, 0.32), metallic=0.78, roughness=0.35)
    caliper_mat = make_mat("SuvCaliper", (0.88, 0.62, 0.10), metallic=0.45, roughness=0.28)
    head_mat = make_mat("SuvHead", (0.95, 0.97, 0.90), metallic=0.1, roughness=0.08, emission=(1.0, 0.96, 0.85), emission_strength=3.4)
    tail_mat = make_mat("SuvTail", (0.98, 0.06, 0.06), metallic=0.1, roughness=0.12, emission=(1.0, 0.08, 0.06), emission_strength=3.0)

    def suv_body_rings():
        specs = [
            (-2.24, 0.86, 0.94, 0.88, 0.36, 0.72, 1.04),
            (-1.72, 0.92, 1.00, 0.92, 0.32, 0.74, 1.08),
            (-0.20, 0.92, 0.99, 0.92, 0.32, 0.72, 1.06),
            (1.05,  0.92, 1.00, 0.90, 0.32, 0.72, 1.02),
            (1.98,  0.88, 0.95, 0.84, 0.34, 0.68, 0.92),
            (2.26,  0.76, 0.84, 0.74, 0.38, 0.62, 0.80),
        ]
        rings = []
        for y, wb, wm, wt, zb, zm, zt in specs:
            rings.append([
                (-wb, y, zb),
                (0.0, y, zb - 0.02),
                (wb, y, zb),
                (wm, y, zm),
                (wt, y, zt),
                (0.0, y, zt + 0.02),
                (-wt, y, zt),
                (-wm, y, zm),
            ])
        return rings

    build_loft_mesh("SuvBody", suv_body_rings, body_mat, smooth=True, subsurf_levels=1)

    def suv_cabin_rings():
        specs = [
            (-2.02, 0.86, 0.74, 1.04, 1.66),
            (-1.20, 0.88, 0.76, 1.06, 1.74),
            (0.45,  0.86, 0.74, 1.04, 1.72),
            (1.12,  0.80, 0.66, 0.98, 1.18),
        ]
        rings = []
        for y, wb, wt, zb, zt in specs:
            rings.append([
                (-wb, y, zb),
                (wb, y, zb),
                (wt, y, zt),
                (0.0, y, zt + 0.03),
                (-wt, y, zt),
            ])
        return rings

    build_loft_mesh("SuvCabin", suv_cabin_rings, glass_mat, smooth=True, subsurf_levels=1)

    bm_r = bmesh.new()
    bmesh.ops.create_cube(bm_r, size=1.0)
    bmesh.ops.scale(bm_r, vec=(1.44, 2.30, 0.08), verts=bm_r.verts)
    create_mesh_obj("SuvRoof", bm_r, body_mat, loc=(0, -0.68, 1.74), bevel_width=0.03)

    for sx in (-0.62, 0.62):
        bm_rr = bmesh.new()
        bmesh.ops.create_cube(bm_rr, size=1.0)
        bmesh.ops.scale(bm_rr, vec=(0.06, 2.05, 0.07), verts=bm_rr.verts)
        create_mesh_obj(f"RoofRail_{'L' if sx < 0 else 'R'}", bm_rr, chrome_mat, loc=(sx, -0.68, 1.81))

    bm_fg = bmesh.new()
    bmesh.ops.create_cube(bm_fg, size=1.0)
    bmesh.ops.scale(bm_fg, vec=(1.28, 0.14, 0.34), verts=bm_fg.verts)
    create_mesh_obj("SuvGrille", bm_fg, dark_mat, loc=(0, 2.24, 0.72), bevel_width=0.02)

    bm_b = bmesh.new()
    bmesh.ops.create_cube(bm_b, size=1.0)
    bmesh.ops.scale(bm_b, vec=(1.86, 0.24, 0.24), verts=bm_b.verts)
    create_mesh_obj("SuvRearBumper", bm_b, dark_mat, loc=(0, -2.22, 0.44), bevel_width=0.03)

    for sx in (-1.04, 1.04):
        bm_m = bmesh.new()
        bmesh.ops.create_cube(bm_m, size=1.0)
        bmesh.ops.scale(bm_m, vec=(0.22, 0.15, 0.12), verts=bm_m.verts)
        create_mesh_obj(f"SuvMirror_{'L' if sx < 0 else 'R'}", bm_m, body_mat, loc=(sx, 0.65, 1.18), bevel_width=0.03)

    for sx in (-0.68, 0.68):
        bm_h = bmesh.new()
        bmesh.ops.create_cube(bm_h, size=1.0)
        bmesh.ops.scale(bm_h, vec=(0.38, 0.14, 0.15), verts=bm_h.verts)
        create_mesh_obj(f"SuvHead_{'L' if sx < 0 else 'R'}", bm_h, head_mat, loc=(sx, 2.20, 0.80), bevel_width=0.02)

        bm_t = bmesh.new()
        bmesh.ops.create_cube(bm_t, size=1.0)
        bmesh.ops.scale(bm_t, vec=(0.40, 0.12, 0.20), verts=bm_t.verts)
        create_mesh_obj(f"SuvTail_{'L' if sx < 0 else 'R'}", bm_t, tail_mat, loc=(sx, -2.22, 0.90), bevel_width=0.02)

    w_r = 0.43
    w_w = 0.30
    make_detailed_wheel("Wheel_FL", w_r, w_w, tire_mat, rim_mat, disc_mat, caliper_mat, (-0.95, 1.34, w_r), spokes=6)
    make_detailed_wheel("Wheel_FR", w_r, w_w, tire_mat, rim_mat, disc_mat, caliper_mat, (0.95, 1.34, w_r), spokes=6)
    make_detailed_wheel("Wheel_RL", w_r, w_w, tire_mat, rim_mat, disc_mat, caliper_mat, (-0.95, -1.34, w_r), spokes=6)
    make_detailed_wheel("Wheel_RR", w_r, w_w, tire_mat, rim_mat, disc_mat, caliper_mat, (0.95, -1.34, w_r), spokes=6)

    ground_scene()
    export_glb("suv.glb")


def build_sedan():
    """Sleek modern sport-sedan for highway traffic (with spoiler lip, side mirrors, alloy rims & calipers)."""
    clear_scene()
    body_mat = make_mat("CarPaint", (0.78, 0.80, 0.84), metallic=0.72, roughness=0.16, coat=0.95, coat_roughness=0.05)
    dark_mat = make_mat("SedanTrim", (0.06, 0.07, 0.09), metallic=0.28, roughness=0.40)
    glass_mat = make_mat("SedanGlass", (0.03, 0.06, 0.10), metallic=0.90, roughness=0.04, coat=1.0, coat_roughness=0.02)
    tire_mat = make_mat("SedanTire", (0.04, 0.04, 0.05), metallic=0.0, roughness=0.86)
    rim_mat = make_mat("SedanRim", (0.86, 0.88, 0.92), metallic=0.92, roughness=0.16)
    disc_mat = make_mat("SedanDisc", (0.26, 0.28, 0.32), metallic=0.78, roughness=0.35)
    caliper_mat = make_mat("SedanCaliper", (0.85, 0.14, 0.12), metallic=0.45, roughness=0.30)
    head_mat = make_mat("SedanHead", (0.96, 0.97, 0.92), metallic=0.1, roughness=0.08, emission=(1.0, 0.96, 0.88), emission_strength=3.4)
    tail_mat = make_mat("TaillightLED", (0.98, 0.06, 0.06), metallic=0.1, roughness=0.12, emission=(1.0, 0.08, 0.06), emission_strength=3.0)

    def sedan_body_rings():
        specs = [
            (-2.22, 0.78, 0.87, 0.78, 0.25, 0.56, 0.84),
            (-1.68, 0.87, 0.95, 0.85, 0.21, 0.58, 0.88),
            (0.65,  0.87, 0.95, 0.85, 0.21, 0.56, 0.86),
            (1.65,  0.85, 0.92, 0.80, 0.21, 0.52, 0.75),
            (2.22,  0.72, 0.81, 0.68, 0.23, 0.44, 0.58),
        ]
        rings = []
        for y, wb, wm, wt, zb, zm, zt in specs:
            rings.append([
                (-wb, y, zb), (0.0, y, zb - 0.01), (wb, y, zb),
                (wm, y, zm), (wt, y, zt), (0.0, y, zt + 0.02),
                (-wt, y, zt), (-wm, y, zm),
            ])
        return rings

    build_loft_mesh("SedanBody", sedan_body_rings, body_mat, smooth=True, subsurf_levels=1)

    def sedan_cabin_rings():
        specs = [
            (-1.45, 0.78, 0.64, 0.86, 1.30),
            (-0.75, 0.80, 0.68, 0.88, 1.42),
            (0.35,  0.78, 0.66, 0.86, 1.40),
            (1.05,  0.72, 0.56, 0.80, 0.92),
        ]
        rings = []
        for y, wb, wt, zb, zt in specs:
            rings.append([(-wb, y, zb), (wb, y, zb), (wt, y, zt), (0.0, y, zt + 0.02), (-wt, y, zt)])
        return rings

    build_loft_mesh("SedanCabin", sedan_cabin_rings, glass_mat, smooth=True, subsurf_levels=1)

    bm_r = bmesh.new()
    bmesh.ops.create_cube(bm_r, size=1.0)
    bmesh.ops.scale(bm_r, vec=(1.22, 1.15, 0.06), verts=bm_r.verts)
    create_mesh_obj("SedanRoof", bm_r, body_mat, loc=(0, -0.20, 1.41), bevel_width=0.025)

    # Sport trunk lip spoiler
    bm_lip = bmesh.new()
    bmesh.ops.create_cube(bm_lip, size=1.0)
    bmesh.ops.scale(bm_lip, vec=(1.52, 0.14, 0.05), verts=bm_lip.verts)
    create_mesh_obj("SedanLipSpoiler", bm_lip, dark_mat, loc=(0, -2.14, 0.88), bevel_width=0.012)

    for sx in (-0.98, 0.98):
        bm_m = bmesh.new()
        bmesh.ops.create_cube(bm_m, size=1.0)
        bmesh.ops.scale(bm_m, vec=(0.20, 0.13, 0.09), verts=bm_m.verts)
        create_mesh_obj(f"SedanMirror_{'L' if sx < 0 else 'R'}", bm_m, body_mat, loc=(sx, 0.52, 0.96), bevel_width=0.022)

    for sx in (-0.60, 0.60):
        bm_h = bmesh.new()
        bmesh.ops.create_cube(bm_h, size=1.0)
        bmesh.ops.scale(bm_h, vec=(0.40, 0.14, 0.11), verts=bm_h.verts)
        create_mesh_obj(f"SedanHead_{'L' if sx < 0 else 'R'}", bm_h, head_mat, loc=(sx, 2.18, 0.56), bevel_width=0.02)

        bm_t = bmesh.new()
        bmesh.ops.create_cube(bm_t, size=1.0)
        bmesh.ops.scale(bm_t, vec=(0.44, 0.10, 0.13), verts=bm_t.verts)
        create_mesh_obj(f"SedanTail_{'L' if sx < 0 else 'R'}", bm_t, tail_mat, loc=(sx, -2.21, 0.72), bevel_width=0.02)

    w_r = 0.35
    w_w = 0.26
    make_detailed_wheel("Wheel_FL", w_r, w_w, tire_mat, rim_mat, disc_mat, caliper_mat, (-0.89, 1.32, w_r), spokes=5)
    make_detailed_wheel("Wheel_FR", w_r, w_w, tire_mat, rim_mat, disc_mat, caliper_mat, (0.89, 1.32, w_r), spokes=5)
    make_detailed_wheel("Wheel_RL", w_r, w_w, tire_mat, rim_mat, disc_mat, caliper_mat, (-0.89, -1.32, w_r), spokes=5)
    make_detailed_wheel("Wheel_RR", w_r, w_w, tire_mat, rim_mat, disc_mat, caliper_mat, (0.89, -1.32, w_r), spokes=5)

    ground_scene()
    export_glb("sedan.glb")


def build_bus():
    """Realistic Himalayan tourist highway coach bus."""
    clear_scene()
    body_mat = make_mat("CarPaint", (0.94, 0.62, 0.10), metallic=0.45, roughness=0.22, coat=0.8, coat_roughness=0.08)
    stripe_mat = make_mat("BusStripe", (0.95, 0.96, 0.98), metallic=0.35, roughness=0.25)
    dark_mat = make_mat("BusTrim", (0.08, 0.09, 0.11), metallic=0.25, roughness=0.50)
    glass_mat = make_mat("BusGlass", (0.03, 0.06, 0.11), metallic=0.92, roughness=0.05, coat=1.0, coat_roughness=0.02)
    tire_mat = make_mat("BusTire", (0.05, 0.05, 0.06), metallic=0.0, roughness=0.88)
    rim_mat = make_mat("BusRim", (0.80, 0.82, 0.86), metallic=0.88, roughness=0.24)
    disc_mat = make_mat("BusBrake", (0.20, 0.22, 0.26), metallic=0.70, roughness=0.40)
    caliper_mat = make_mat("BusCaliper", (0.30, 0.32, 0.36), metallic=0.60, roughness=0.40)
    head_mat = make_mat("BusHead", (0.98, 0.96, 0.88), metallic=0.1, roughness=0.1, emission=(1.0, 0.95, 0.82), emission_strength=3.2)
    tail_mat = make_mat("TaillightLED", (0.98, 0.06, 0.06), metallic=0.1, roughness=0.12, emission=(1.0, 0.08, 0.06), emission_strength=2.8)

    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(2.42, 8.60, 2.52), verts=bm.verts)
    create_mesh_obj("BusBody", bm, body_mat, loc=(0, 0, 1.72), bevel_width=0.12, bevel_segs=2)

    bm_st = bmesh.new()
    bmesh.ops.create_cube(bm_st, size=1.0)
    bmesh.ops.scale(bm_st, vec=(2.46, 8.40, 0.34), verts=bm_st.verts)
    create_mesh_obj("BusStripe", bm_st, stripe_mat, loc=(0, 0, 1.28), bevel_width=0.02)

    bm_gl = bmesh.new()
    bmesh.ops.create_cube(bm_gl, size=1.0)
    bmesh.ops.scale(bm_gl, vec=(2.45, 7.80, 0.92), verts=bm_gl.verts)
    create_mesh_obj("BusSideWindows", bm_gl, glass_mat, loc=(0, 0.12, 2.18), bevel_width=0.03)

    bm_ws = bmesh.new()
    bmesh.ops.create_cube(bm_ws, size=1.0)
    bmesh.ops.scale(bm_ws, vec=(2.20, 0.18, 1.18), verts=bm_ws.verts)
    create_mesh_obj("BusWindshield", bm_ws, glass_mat, loc=(0, 4.28, 2.08), rot=(-0.08, 0, 0), bevel_width=0.03)

    bm_ac = bmesh.new()
    bmesh.ops.create_cube(bm_ac, size=1.0)
    bmesh.ops.scale(bm_ac, vec=(1.45, 2.80, 0.28), verts=bm_ac.verts)
    create_mesh_obj("BusRoofAC", bm_ac, stripe_mat, loc=(0, -0.3, 3.08), bevel_width=0.06)

    bm_fb = bmesh.new()
    bmesh.ops.create_cube(bm_fb, size=1.0)
    bmesh.ops.scale(bm_fb, vec=(2.44, 0.26, 0.36), verts=bm_fb.verts)
    create_mesh_obj("BusFrontBumper", bm_fb, dark_mat, loc=(0, 4.26, 0.64), bevel_width=0.04)

    bm_rb = bmesh.new()
    bmesh.ops.create_cube(bm_rb, size=1.0)
    bmesh.ops.scale(bm_rb, vec=(2.44, 0.26, 0.36), verts=bm_rb.verts)
    create_mesh_obj("BusRearBumper", bm_rb, dark_mat, loc=(0, -4.26, 0.64), bevel_width=0.04)

    for sx in (-1.34, 1.34):
        bm_m = bmesh.new()
        bmesh.ops.create_cube(bm_m, size=1.0)
        bmesh.ops.scale(bm_m, vec=(0.14, 0.24, 0.36), verts=bm_m.verts)
        create_mesh_obj(f"BusMirror_{'L' if sx < 0 else 'R'}", bm_m, dark_mat, loc=(sx, 4.15, 2.02), bevel_width=0.02)

    for sx in (-0.88, 0.88):
        bm_h = bmesh.new()
        bmesh.ops.create_cube(bm_h, size=1.0)
        bmesh.ops.scale(bm_h, vec=(0.42, 0.14, 0.18), verts=bm_h.verts)
        create_mesh_obj(f"BusHead_{'L' if sx < 0 else 'R'}", bm_h, head_mat, loc=(sx, 4.32, 0.88), bevel_width=0.02)

        bm_t = bmesh.new()
        bmesh.ops.create_cube(bm_t, size=1.0)
        bmesh.ops.scale(bm_t, vec=(0.34, 0.14, 0.48), verts=bm_t.verts)
        create_mesh_obj(f"BusTail_{'L' if sx < 0 else 'R'}", bm_t, tail_mat, loc=(sx, -4.32, 1.05), bevel_width=0.02)

    w_r = 0.50
    w_w = 0.34
    make_detailed_wheel("Wheel_FL", w_r, w_w, tire_mat, rim_mat, disc_mat, caliper_mat, (-1.12, 2.55, w_r), spokes=6)
    make_detailed_wheel("Wheel_FR", w_r, w_w, tire_mat, rim_mat, disc_mat, caliper_mat, (1.12, 2.55, w_r), spokes=6)
    make_detailed_wheel("Wheel_RL", w_r, w_w, tire_mat, rim_mat, disc_mat, caliper_mat, (-1.12, -2.40, w_r), spokes=6)
    make_detailed_wheel("Wheel_RR", w_r, w_w, tire_mat, rim_mat, disc_mat, caliper_mat, (1.12, -2.40, w_r), spokes=6)

    ground_scene()
    export_glb("bus.glb")


def build_pedestrian():
    """Realistic sculpted 3D human character with articulated hip/shoulder/knee/elbow/head pivots for natural walking."""
    clear_scene()
    skin_mat = make_mat("HumanSkin", (0.76, 0.55, 0.41), metallic=0.0, roughness=0.68)
    hair_mat = make_mat("HumanHair", (0.08, 0.07, 0.07), metallic=0.05, roughness=0.78)
    shirt_mat = make_mat("HumanShirt", (0.82, 0.18, 0.18), metallic=0.0, roughness=0.78)
    pants_mat = make_mat("HumanPants", (0.14, 0.19, 0.29), metallic=0.0, roughness=0.84)
    shoe_mat = make_mat("HumanShoes", (0.12, 0.10, 0.09), metallic=0.05, roughness=0.62)
    accent_mat = make_mat("HumanAccent", (0.90, 0.68, 0.18), metallic=0.05, roughness=0.70)

    def make_pivot(name, loc, parent=None):
        p = bpy.data.objects.new(name, None)
        bpy.context.collection.objects.link(p)
        p.location = loc
        if parent:
            p.parent = parent
        return p

    def make_capsule_part(name, r_top, r_bot, length, mat, parent, loc=(0, 0, 0)):
        bm = bmesh.new()
        bmesh.ops.create_cone(
            bm,
            cap_ends=True,
            cap_tris=False,
            segments=12,
            radius1=r_bot,
            radius2=r_top,
            depth=length,
        )
        # Shift so origin is at top joint and limb hangs down along -Z
        bmesh.ops.translate(bm, verts=bm.verts, vec=(0, 0, -length * 0.5))
        obj = create_mesh_obj(name, bm, mat, loc=loc, smooth=True, bevel_width=min(r_bot, r_top) * 0.25, bevel_segs=1)
        obj.parent = parent
        return obj

    # Root pelvis pivot at hip height (0.88m)
    pelvis = make_pivot("Pelvis", (0, 0, 0.88))

    # Sculpted Torso (lofts from waist -> chest -> shoulders)
    def torso_rings():
        specs = [
            (-0.08, 0.15, 0.11),
            (0.06,  0.14, 0.10),
            (0.28,  0.19, 0.12),
            (0.46,  0.22, 0.12),
            (0.54,  0.17, 0.10),
        ]
        rings = []
        segs = 12
        for z, rx, ry in specs:
            ring = []
            for i in range(segs):
                a = (i / segs) * math.tau
                ring.append((math.cos(a) * rx, math.sin(a) * ry, z))
            rings.append(ring)
        return rings

    torso = build_loft_mesh("Torso", torso_rings, shirt_mat, smooth=True, subsurf_levels=1)
    torso.parent = pelvis

    # Belt / Scarf Waist Trim
    bm_belt = bmesh.new()
    bmesh.ops.create_cone(bm_belt, cap_ends=True, cap_tris=False, segments=14, radius1=0.155, radius2=0.15, depth=0.06)
    belt = create_mesh_obj("WaistBelt", bm_belt, accent_mat, loc=(0, 0, 0.02))
    belt.parent = pelvis

    # Neck & Head Pivot
    head_piv = make_pivot("HeadPivot", (0, 0, 0.55), pelvis)
    bm_neck = bmesh.new()
    bmesh.ops.create_cone(bm_neck, cap_ends=True, cap_tris=False, segments=10, radius1=0.058, radius2=0.052, depth=0.10)
    neck = create_mesh_obj("Neck", bm_neck, skin_mat, loc=(0, 0, 0.04))
    neck.parent = head_piv

    bm_head = bmesh.new()
    bmesh.ops.create_uvsphere(bm_head, u_segments=14, v_segments=10, radius=0.115)
    bmesh.ops.scale(bm_head, vec=(0.92, 1.0, 1.12), verts=bm_head.verts)
    head = create_mesh_obj("Head", bm_head, skin_mat, loc=(0, 0.01, 0.18))
    head.parent = head_piv

    # Hair cap (sculpted sphere cap)
    bm_hair = bmesh.new()
    bmesh.ops.create_uvsphere(bm_hair, u_segments=14, v_segments=10, radius=0.122)
    bmesh.ops.scale(bm_hair, vec=(0.95, 1.03, 1.08), verts=bm_hair.verts)
    # Trim lower front face verts so face is clearly visible
    del_verts = [v for v in bm_hair.verts if v.co.z < -0.015 and v.co.y > -0.02]
    bmesh.ops.delete(bm_hair, geom=del_verts, context="VERTS")
    hair = create_mesh_obj("Hair", bm_hair, hair_mat, loc=(0, -0.005, 0.195))
    hair.parent = head_piv

    # Articulated Arms (Upper Arm -> Elbow -> Forearm + Hand)
    for side_name, sx in [("Left", -0.24), ("Right", 0.24)]:
        arm_piv = make_pivot(f"{side_name}Arm", (sx, 0, 0.48), pelvis)
        make_capsule_part(f"{side_name}UpperArm", 0.055, 0.046, 0.29, shirt_mat, arm_piv)
        elbow_piv = make_pivot(f"{side_name}Forearm", (0, 0, -0.28), arm_piv)
        make_capsule_part(f"{side_name}LowerArm", 0.044, 0.036, 0.27, skin_mat, elbow_piv)
        bm_hand = bmesh.new()
        bmesh.ops.create_uvsphere(bm_hand, u_segments=8, v_segments=6, radius=0.042)
        hand = create_mesh_obj(f"{side_name}Hand", bm_hand, skin_mat, loc=(0, 0, -0.28))
        hand.parent = elbow_piv

    # Articulated Legs (Thigh -> Knee -> Shin + Shoe)
    for side_name, sx in [("Left", -0.105), ("Right", 0.105)]:
        leg_piv = make_pivot(f"{side_name}Leg", (sx, 0, -0.04), pelvis)
        make_capsule_part(f"{side_name}Thigh", 0.082, 0.064, 0.42, pants_mat, leg_piv)
        knee_piv = make_pivot(f"{side_name}Shin", (0, 0, -0.41), leg_piv)
        make_capsule_part(f"{side_name}Calf", 0.062, 0.046, 0.39, pants_mat, knee_piv)
        bm_shoe = bmesh.new()
        bmesh.ops.create_cube(bm_shoe, size=1.0)
        bmesh.ops.scale(bm_shoe, vec=(0.095, 0.21, 0.075), verts=bm_shoe.verts)
        shoe = create_mesh_obj(f"{side_name}Shoe", bm_shoe, shoe_mat, loc=(0, 0.045, -0.40), bevel_width=0.02)
        shoe.parent = knee_piv

    ground_scene()
    export_glb("pedestrian.glb")


if __name__ == "__main__":
    build_supercar()
    build_suv()
    build_sedan()
    build_bus()
    build_pedestrian()
    print("Upgraded realistic sports car & human character GLB models built successfully!")
