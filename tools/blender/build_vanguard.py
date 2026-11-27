"""Reproducible, reference-led Vanguard mesh, skin and in-place clips (Blender 5.2).

Run: blender --background --factory-startup --python tools/blender/build_vanguard.py
Outputs remain in build/vanguard until explicitly promoted; no gameplay files touched.
Model coordinates: metres, Z up, -Y forward; glTF export converts to Y up, +Z forward.
"""
from pathlib import Path
import argparse
import hashlib
import json
import math
import sys

import bpy
import bmesh
import numpy as np
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser()
parser.add_argument('--output', type=Path, default=ROOT / 'build/vanguard')
parser.add_argument('--render', action='store_true')
args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])
OUT = args.output.resolve()
OUT.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.fps = 30
scene.frame_start = 0
scene.unit_settings.system = 'METRIC'

# Reference preparation: fail closed on stale/missing canonical art.
manifest = json.loads((ROOT / 'media/unit-production/reference-manifest.json').read_text())
provenance = []
for item in manifest['references']:
    if item['unit'] != 'Vanguard' or item['status'] != 'canonical':
        continue
    path = ROOT / 'media/unit-production' / item['package_path']
    assert hashlib.md5(path.read_bytes()).hexdigest() == item['md5'], str(path)
    provenance.append({'path': item['package_path'], 'md5': item['md5']})
source = bpy.data.images.load(str(ROOT / 'media/unit-production/canonical/vanguard/vanguard_turnaround.png'))
w, h = source.size
pixels = np.array(source.pixels[:], dtype=np.float32).reshape(h, w, 4)

def crop(x0, y0, x1, y1, size):
    """Top-left pixel coordinates in the canonical 1448x1086 sheet."""
    xs = np.linspace(x0 / 1448 * w, x1 / 1448 * w - 1, size).astype(int)
    ys = np.linspace(h - y1 / 1086 * h, h - y0 / 1086 * h - 1, size).astype(int)
    return pixels[ys[:, None], xs[None, :]].copy()

def save_image(name, data):
    image = bpy.data.images.new(name, width=data.shape[1], height=data.shape[0], alpha=False)
    image.pixels.foreach_set(data.ravel())
    image.filepath_raw = str(OUT / (name + '.png'))
    image.file_format = 'PNG'
    image.save()
    image.pack()
    return image

# Four material swatches, with UV islands kept inside each quadrant.
atlas = np.ones((1024, 1024, 4), dtype=np.float32)
orm = np.ones_like(atlas)
swatches = [(58, 922, 134, 997), (175, 922, 251, 997),
            (286, 922, 362, 997), (406, 922, 480, 997)]
for i, box in enumerate(swatches):
    x, y = (i % 2) * 512, (i // 2) * 512
    atlas[y:y+512, x:x+512] = crop(*box, 512)
    atlas[y:y+512, x:x+512, :3] *= [0.50, 0.72, 0.65, 1.0][i]
    orm[y:y+512, x:x+512, 1] = [0.48, 0.42, 0.85, 0.95][i]
    orm[y:y+512, x:x+512, 2] = [0.82, 0.72, 0.0, 0.0][i]
base_image = save_image('vanguard-surface', atlas)
orm_image = save_image('vanguard-orm', orm)
orm_image.colorspace_settings.name = 'Non-Color'
team_pixels = crop(522, 922, 597, 997, 512)
# Neutral weathering is multiplied by runtime faction tint, never baked teal.
gray = np.clip(np.mean(team_pixels[:, :, :3], axis=2) * 2.8, 0.22, 1.0)
team_pixels[:, :, :3] = gray[:, :, None]
team_image = save_image('vanguard-team-neutral', team_pixels)

def material(name, image, packed=None):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    bsdf = nodes.get('Principled BSDF')
    tex = nodes.new('ShaderNodeTexImage'); tex.image = image
    links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
    if packed:
        tex2 = nodes.new('ShaderNodeTexImage'); tex2.image = packed
        separate = nodes.new('ShaderNodeSeparateColor')
        links.new(tex2.outputs['Color'], separate.inputs[0])
        links.new(separate.outputs['Green'], bsdf.inputs['Roughness'])
        links.new(separate.outputs['Blue'], bsdf.inputs['Metallic'])
    else:
        bsdf.inputs['Metallic'].default_value = 0.25
        bsdf.inputs['Roughness'].default_value = 0.65
    return mat

surface = material('SURFACE', base_image, orm_image)
team = material('TEAM', team_image)

# Mesh construction from tailored cross-sections and inset plate boundaries.
# Geometry is collected into one skinned mesh/two primitives, not rigid scene nodes.
verts, faces, assignments, regions, smooth_faces = [], [], [], [], []

def vertex(point, weights):
    verts.append(tuple(point)); assignments.append(weights if isinstance(weights, dict) else {weights: 1.0})
    return len(verts)-1

def face(indices, region, smooth=False):
    faces.append(indices); regions.append(region); smooth_faces.append(smooth)

def loft(rings, weights, region=0, segments=12, phase=0):
    """Each ring is (x,y,z,half-width,half-depth); controlled quad topology."""
    ids = []
    for k, (x, y, z, rx, ry) in enumerate(rings):
        weight = weights[k] if isinstance(weights, list) else weights
        ids.append([vertex((x + rx*math.cos(phase+i*math.tau/segments),
                            y + ry*math.sin(phase+i*math.tau/segments), z), weight)
                    for i in range(segments)])
    for a, b in zip(ids, ids[1:]):
        for i in range(segments):
            face([a[i], a[(i+1)%segments], b[(i+1)%segments], b[i]], region, True)
    face(list(reversed(ids[0])), region); face(ids[-1], region)

def plate(outline, depth, weights, region=0, rim=1, inset=.88):
    """Closed beveled/inset armor shell, outlined in X/Z with front-facing -Y."""
    center = sum((Vector(p) for p in outline), Vector()) / len(outline)
    back = [vertex(Vector(p) + Vector((0, depth, 0)), weights) for p in outline]
    border = [vertex(p, weights) for p in outline]
    inner = [vertex(center + (Vector(p)-center)*inset + Vector((0,-.008,0)), weights) for p in outline]
    n = len(outline)
    for i in range(n):
        j = (i+1)%n
        face([back[i],back[j],border[j],border[i]], 0)
        face([border[i],border[j],inner[j],inner[i]], rim)
    face(inner, region); face(list(reversed(back)), 2)

def band(x,y,z,rx,ry,bone,region=1,height=.018):
    loft([(x,y,z-height/2,rx,ry),(x,y,z+height/2,rx,ry)],bone,region)

# Skeleton joints; all local X axes point across the body for predictable poses.
joints = {
    'Root': ((0,0,0), None), 'Pelvis': ((0,0,.91),'Root'),
    'Spine': ((0,0,1.10),'Pelvis'), 'Chest': ((0,0,1.34),'Spine'),
    'Head': ((0,0,1.57),'Chest'),
}
for side, s in [('L',1),('R',-1)]:
    joints.update({
        'UpperArm.'+side: ((s*.31,0,1.43),'Chest'),
        'Forearm.'+side: ((s*.405,-.025,1.14),'UpperArm.'+side),
        'Hand.'+side: ((s*.455,-.07,.90),'Forearm.'+side),
        'Thigh.'+side: ((s*.135,0,.91),'Pelvis'),
        'Shin.'+side: ((s*.15,-.02,.51),'Thigh.'+side),
        'Foot.'+side: ((s*.16,0,.13),'Shin.'+side),
    })
joints['Shield'] = ((.46,-.25,1.02),'Hand.L')
joints['Weapon'] = ((-.46,-.08,.86),'Hand.R')
joints['WeaponTip'] = ((-.49,-.11,.20),'Weapon')

# Continuous fitted gambeson: blended skin at waist and shoulder transitions.
loft([(0,0,.88,.19,.115),(0,0,1.02,.19,.13),(0,0,1.18,.215,.14),
      (0,0,1.36,.255,.15),(0,0,1.46,.235,.12),(0,0,1.50,.11,.095)],
     ['Pelvis',{'Pelvis':.5,'Spine':.5},'Spine',{'Spine':.35,'Chest':.65},'Chest','Chest'],2,16)
# Shaped breastplate: flared rib cage, central ridge and overlapping lower lames.
loft([(0,-.005,1.10,.195,.143),(0,-.012,1.23,.235,.165),
      (0,0,1.39,.26,.17),(0,0,1.46,.205,.135)],'Chest',0,12,math.pi/12)
for z,rx,ry in [(1.105,.198,.146),(1.18,.215,.16),(1.46,.207,.138)]:
    band(0,-.008,z,rx,ry,'Chest',1,.014)
plate([(-.18,-.148,1.39),(0,-.192,1.43),(.18,-.148,1.39),
       (.16,-.17,1.27),(0,-.20,1.22),(-.16,-.17,1.27)],.015,'Chest',0,1,.96)
loft([(0,0,1.48,.115,.105),(0,0,1.56,.105,.095)],'Head',2)
band(0,0,1.50,.129,.115,'Chest',1,.022)

# Enclosed helmet: dome, brow, angular visor, narrow dark eye slot.
loft([(0,0,1.57,.123,.12),(0,0,1.68,.145,.145),(0,.005,1.78,.12,.125),
      (0,.01,1.84,.07,.075),(0,.01,1.86,.018,.022)],'Head',0,16)
band(0,0,1.68,.148,.148,'Head',1,.016)
plate([(-.127,-.106,1.66),(0,-.177,1.65),(.127,-.106,1.66),
       (.10,-.13,1.57),(0,-.176,1.525),(-.10,-.13,1.57)],.018,'Head',0,1,.96)
plate([(-.11,-.136,1.686),(.11,-.136,1.686),(.09,-.157,1.66),(-.09,-.157,1.66)],.003,'Head',2,0,.94)
plate([(-.013,-.153,1.68),(.013,-.153,1.68),(.012,-.116,1.80),
       (.008,-.02,1.866),(-.008,-.02,1.866),(-.012,-.116,1.80)],.006,'Head',1,1)

# Belt, front split tabard, layered hip plates and strapped armored legs.
loft([(0,0,1.005,.209,.153),(0,0,1.067,.211,.153)],'Pelvis',2,16)
plate([(-.047,-.16,1.072),(.047,-.16,1.072),(.047,-.16,1.005),(-.047,-.16,1.005)],.012,'Pelvis',2,1,.73)
for s,side in [(1,'L'),(-1,'R')]:
    thigh,shin,foot='Thigh.'+side,'Shin.'+side,'Foot.'+side
    # Continuous soft leg between armor shells; knee region blends two joints.
    loft([(s*.135,0,.93,.104,.105),(s*.14,0,.72,.112,.10),
          (s*.15,-.02,.53,.084,.081),(s*.152,-.015,.46,.079,.075),
          (s*.16,0,.16,.058,.06)],
         [thigh,thigh,{thigh:.65,shin:.35},{thigh:.1,shin:.9},shin],2)
    for z in [.96,.875,.79]:
        plate([(s*.04,-.14,z),(s*.235,-.11,z+.02),(s*.27,-.10,z-.13),
               (s*.045,-.155,z-.14)],.025,thigh,0,1,.94)
    plate([(s*.012,-.173,1.0),(s*.09,-.165,1.0),(s*.125,-.18,.64),
           (s*.012,-.185,.66)],.007,thigh,3,3)
    # Tapered greaves, kneecap with central ridge, articulated boot/toe.
    loft([(s*.16,0,.16,.070,.075),(s*.157,0,.25,.08,.083),
          (s*.15,-.01,.42,.095,.092),(s*.15,-.015,.46,.09,.087)],shin,0)
    for z in [.19,.40,.455]: band(s*.15,-.005,z,.094 if z>.3 else .073,.094 if z>.3 else .078,shin,1,.014)
    plate([(s*.15-.09,-.10,.56),(s*.15,-.145,.59),(s*.15+.09,-.10,.56),
           (s*.15+.075,-.12,.49),(s*.15,-.15,.47),(s*.15-.075,-.12,.49)],.022,shin,0,1,.9)
    loft([(s*.16,-.065,.025,.092,.17),(s*.16,-.07,.065,.095,.175),
          (s*.16,-.055,.12,.082,.148),(s*.16,-.005,.17,.065,.077)],foot,0)
    band(s*.16,-.065,.036,.096,.174,foot,2,.024)
    # Pauldron contour with asymmetric left shield-side coverage.
    arm,fore,hand='UpperArm.'+side,'Forearm.'+side,'Hand.'+side
    loft([(s*.315,0,1.39,.127,.15),(s*.31,0,1.47,.136,.155),
          (s*.305,0,1.525,.085,.105)],arm,0)
    plate([(s*.225,-.09,1.51),(s*.335,-.14,1.51),(s*.46,-.09,1.38),
           (s*.335,-.13,1.32),(s*.235,-.125,1.40)],.018,arm,4,1,.88)
    loft([(s*.325,0,1.40,.083,.088),(s*.37,-.01,1.24,.073,.079),
          (s*.405,-.025,1.14,.076,.08),(s*.44,-.055,.99,.061,.067),
          (s*.455,-.07,.90,.052,.056)],
         [arm,arm,{arm:.55,fore:.45},fore,fore],2)
    loft([(s*.443,-.053,.98,.07,.075),(s*.42,-.04,1.12,.088,.09)],fore,0)
    for z,x in [(1.125,.419),(.99,.44)]: band(s*x,-.045,z,.088 if z>1 else .072,.092 if z>1 else .077,fore,1,.018)
    loft([(s*.462,-.075,.81,.055,.062),(s*.457,-.07,.9,.061,.063),
          (s*.45,-.065,.94,.058,.06)],hand,0)
    for z in [.82,.845,.87]: band(s*.46,-.075,z,.057,.064,hand,0,.012)

# Canonical broad asymmetric clipped rectangular/kite shield with steel/brass rim.
shield_outline=[(.215,-.30,1.45),(.60,-.30,1.51),(.695,-.30,1.39),
                (.67,-.30,.68),(.48,-.30,.43),(.245,-.30,.67)]
plate(shield_outline,.065,'Shield',0,1,.96)
c=sum((Vector(p) for p in shield_outline),Vector())/6
plate([c+(Vector(p)-c)*.88+Vector((0,-.019,0)) for p in shield_outline],.01,'Shield',4,0,.91)
# Rear leather grip/brace and visible corner rivets.
plate([(.38,-.224,1.22),(.52,-.224,1.22),(.52,-.224,.91),(.38,-.224,.91)],.025,'Shield',2,1,.9)
for p in shield_outline:
    q=c+(Vector(p)-c)*.94+Vector((0,-.03,0))
    plate([(q.x-.009,q.y,q.z+.009),(q.x+.009,q.y,q.z+.009),
           (q.x+.009,q.y,q.z-.009),(q.x-.009,q.y,q.z-.009)],.007,'Shield',1,1)

# Compact one-handed sword with a bevel/ridge and independent hand attachment.
plate([(-.51,-.09,.76),(-.425,-.09,.76),(-.437,-.09,.29),
       (-.48,-.11,.20),(-.519,-.09,.29)],.024,'Weapon',0,1,.81)
plate([(-.505,-.112,.72),(-.476,-.125,.72),(-.48,-.13,.24),(-.508,-.112,.30)],.005,'Weapon',0,0)
loft([(-.465,-.08,.755,.026,.028),(-.465,-.08,.91,.026,.028)],'Weapon',2,8)
plate([(-.565,-.105,.765),(-.365,-.105,.765),(-.37,-.105,.735),(-.56,-.105,.735)],.045,'Weapon',1,1)
loft([(-.465,-.08,.91,.037,.037),(-.465,-.08,.948,.025,.025)],'Weapon',1,8)

mesh=bpy.data.meshes.new('Vanguard tailored topology')
mesh.from_pydata(verts,[],faces); mesh.update()
obj=bpy.data.objects.new('Vanguard',mesh); scene.collection.objects.link(obj)
obj.data.materials.append(surface); obj.data.materials.append(team)
uv=mesh.uv_layers.new(name='MaterialAtlas')
for poly,region,smooth in zip(mesh.polygons,regions,smooth_faces):
    poly.material_index=1 if region==4 else 0
    poly.use_smooth=smooth
    # Face-local planar projection, guttered into its matching swatch.
    coords=[Vector(verts[mesh.loops[i].vertex_index]) for i in poly.loop_indices]
    normal=poly.normal
    drop=max(range(3),key=lambda k:abs(normal[k])); axes=[k for k in range(3) if k!=drop]
    lo=[min(v[a] for v in coords) for a in axes]; hi=[max(v[a] for v in coords) for a in axes]
    for i,v in zip(poly.loop_indices,coords):
        u=(v[axes[0]]-lo[0])/max(hi[0]-lo[0],.001)
        t=(v[axes[1]]-lo[1])/max(hi[1]-lo[1],.001)
        uv.data[i].uv=(.03+.94*u,.03+.94*t) if region==4 else ((region%2)*.5+.015+.47*u,(region//2)*.5+.015+.47*t)
for name in joints: obj.vertex_groups.new(name=name)
for i,weights in enumerate(assignments):
    total=sum(weights.values())
    for name,weight in weights.items(): obj.vertex_groups[name].add([i],weight/total,'REPLACE')
# Recalculate consistent normals without destroying intentional armor seams/UVs.
bm=bmesh.new(); bm.from_mesh(mesh)
bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces)); bm.to_mesh(mesh); bm.free()

rigdata=bpy.data.armatures.new('Vanguard compact humanoid')
rig=bpy.data.objects.new('ModelRoot',rigdata); scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active=rig; rig.select_set(True)
bpy.ops.object.mode_set(mode='EDIT')
for name,(point,parent) in joints.items():
    bone=rigdata.edit_bones.new(name); bone.head=point; bone.tail=Vector(point)+Vector((0,0,.08))
    if parent: bone.parent=rigdata.edit_bones[parent]
bpy.ops.object.mode_set(mode='OBJECT')
obj.parent=rig
modifier=obj.modifiers.new('Humanoid skin','ARMATURE'); modifier.object=rig
for bone in rig.pose.bones: bone.rotation_mode='XYZ'

def pose(frame, rotations=None, pelvis_z=0):
    rotations=rotations or {}
    for bone in rig.pose.bones:
        bone.rotation_euler=tuple(math.radians(v) for v in rotations.get(bone.name,(0,0,0)))
        bone.location=(0,pelvis_z,0) if bone.name=='Pelvis' else (0,0,0)
        bone.keyframe_insert('rotation_euler',frame=frame,group=bone.name)
        bone.keyframe_insert('location',frame=frame,group=bone.name)

def action(name, frames):
    rig.animation_data_create(); rig.animation_data.action=None
    a=bpy.data.actions.new(name); rig.animation_data.action=a
    for frame,rotations,z in frames: pose(frame-1,rotations,z)
    # Blender 5 actions use slots; NLA strip names are the glTF clip contract.
    track=rig.animation_data.nla_tracks.new(); track.name=name
    strip=track.strips.new(name,0,a); strip.name=name
    track.mute=True
    return a

actions={}
actions['Idle']=action('Idle',[(1,{},0),(31,{'Chest':(-1,0,0),'Forearm.L':(-2,0,0),'Head':(0,0,1)},.004),(61,{},0)])
# Analytic two-link jog: 0.68m stance travel / 0.2s = 3.4m/s at 1x.
# The existing renderer multiplies playback by displacement/0.34m per 100ms tick.
move=[]
for f in range(31):
    t=f/30; rotations={'Chest':(1,0,2*math.sin(math.tau*t)), 'Shield':(0,0,2*math.sin(math.tau*t))}
    for side,offset in [('L',0),('R',.5)]:
        p=(t+offset)%1
        y=-.34+1.36*p if p<.5 else .34-1.36*(p-.5)
        lift=0 if p<.5 else .09*math.sin(math.tau*(p-.5))
        # Rest shin already bends slightly; solve from hip to ankle in sagittal plane.
        dy=y; down=.70-lift
        l1=math.hypot(.4,.02); l2=math.hypot(.38,.02)
        dist=min(math.hypot(dy,down),l1+l2-.001)
        bend=math.acos(max(-1,min(1,(l1*l1+dist*dist-l2*l2)/(2*l1*dist))))
        upper=math.atan2(dy,down)-bend
        lower=math.pi-math.acos(max(-1,min(1,(l1*l1+l2*l2-dist*dist)/(2*l1*l2))))
        # Correct for the small forward rest-knee offset.
        a=math.degrees(upper)+math.degrees(math.atan2(.02,.4))
        b=math.degrees(lower)-math.degrees(math.atan2(.02,.4))-math.degrees(math.atan2(.02,.38))
        rotations['Thigh.'+side]=(a,0,0); rotations['Shin.'+side]=(b,0,0)
        rotations['Foot.'+side]=(-a-b,0,0)
        rotations['UpperArm.'+side]=(-a*.22,0,0)
        rotations['Forearm.'+side]=(-5,0,0)
    move.append((1+f*.4,rotations,-.08))
actions['Move']=action('Move',move)
actions['Attack']=action('Attack',[
    (1,{'UpperArm.R':(-28,0,-8),'Forearm.R':(-25,0,0)},0),
    (4,{'UpperArm.R':(-135,0,-15),'Forearm.R':(-35,0,0),'Chest':(0,0,-12),'Shield':(-8,0,0)},0),
    (7,{'UpperArm.R':(-70,0,16),'Forearm.R':(-8,0,0),'Chest':(8,0,12)},-.025),
    (11,{'UpperArm.R':(-28,0,8),'Chest':(4,0,7)},-.012),(19,{},0)])
actions['Hit']=action('Hit',[(1,{},0),(3,{'Chest':(-12,0,-5),'Head':(7,0,0),'Forearm.L':(-10,0,0)},-.035),(9,{},0)])
# Complete collapse within the existing renderer's ~0.7 second cleanup window.
actions['Death']=action('Death',[(1,{},0),
    (5,{'Pelvis':(-12,0,10),'Thigh.L':(-35,0,0),'Shin.L':(65,0,0),'Chest':(18,0,0)},-.20),
    (12,{'Pelvis':(-70,0,12),'Thigh.L':(-15,0,0),'Shin.L':(25,0,0),'UpperArm.R':(-20,0,35),'UpperArm.L':(-15,0,-20)},-.68),
    (19,{'Pelvis':(-88,0,8),'Thigh.L':(-10,0,0),'Shin.L':(15,0,0),'UpperArm.R':(-15,0,35),'UpperArm.L':(-12,0,-20)},-.74),
    (22,{'Pelvis':(-88,0,8),'Thigh.L':(-10,0,0),'Shin.L':(15,0,0),'UpperArm.R':(-15,0,35),'UpperArm.L':(-12,0,-20)},-.74)])
rig.animation_data.action=None
for track in rig.animation_data.nla_tracks: track.mute=False
scene.frame_set(1)
scene.frame_end=60
bpy.ops.object.select_all(action='DESELECT'); obj.select_set(True); rig.select_set(True)
bpy.context.view_layer.objects.active=rig
# Selection export excludes QA cameras, lights and ground.
bpy.ops.export_scene.gltf(filepath=str(OUT/'unit-vanguard.glb'),export_format='GLB',
    use_selection=True,export_yup=True,export_animations=True,export_animation_mode='NLA_TRACKS',
    export_force_sampling=True,export_skins=True,export_all_influences=False,
    export_def_bones=False,export_materials='EXPORT',export_extras=True)
for track in rig.animation_data.nla_tracks: track.mute=True
rig.animation_data.action=actions['Idle']; scene.frame_set(1)
bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'vanguard.blend'))
(OUT/'provenance.json').write_text(json.dumps({'blender':bpy.app.version_string,
    'references':provenance,'method':'Tailored cross-section mesh and inset armor shells; canonical material swatches',
    'review':'Import candidate; manual gameplay visual/FPS acceptance pending'},indent=2)+'\n')

if args.render:
    # QA only: faction tint, matte floor and repeatable elevated camera.
    nodes=team.node_tree.nodes; links=team.node_tree.links
    tex=next(n for n in nodes if n.type=='TEX_IMAGE'); bsdf=nodes.get('Principled BSDF')
    tint=nodes.new('ShaderNodeMixRGB'); tint.blend_type='MULTIPLY'; tint.inputs[0].default_value=1
    tint.inputs[2].default_value=(.10,.62,.48,1)
    links.new(tex.outputs['Color'],tint.inputs[1]); links.new(tint.outputs[0],bsdf.inputs['Base Color'])
    bpy.ops.mesh.primitive_plane_add(size=200)
    ground=bpy.context.object; ground.name='QA ground'; ground.location.z=-.012
    mat=bpy.data.materials.new('QA floor'); mat.diffuse_color=(.065,.078,.085,1); ground.data.materials.append(mat)
    world=bpy.data.worlds.new('QA world'); scene.world=world; world.use_nodes=True
    world.node_tree.nodes['Background'].inputs[0].default_value=(.25,.30,.36,1)
    world.node_tree.nodes['Background'].inputs[1].default_value=.6
    for location,power,size in [((-3,-4,6),950,4),((4,-1,3),650,3),((1,3,5),1200,3)]:
        bpy.ops.object.light_add(type='AREA',location=location)
        light=bpy.context.object; light.data.energy=power; light.data.shape='DISK'; light.data.size=size
        light.rotation_euler=(Vector((0,0,1))-light.location).to_track_quat('-Z','Y').to_euler()
    bpy.ops.object.camera_add(location=(3,-5,3.2)); camera=bpy.context.object
    camera.rotation_euler=(Vector((0,0,.95))-camera.location).to_track_quat('-Z','Y').to_euler()
    camera.data.type='ORTHO'; camera.data.ortho_scale=2.65; scene.camera=camera
    scene.render.engine='CYCLES'; scene.cycles.samples=16; scene.cycles.use_denoising=True
    scene.render.resolution_x=640; scene.render.resolution_y=640; scene.render.resolution_percentage=100
    for name,frame in [('Idle',0),('Move',3),('Attack',6),('Hit',2),('Death',18)]:
        rig.animation_data.action=actions[name]; scene.frame_set(frame)
        scene.render.filepath=str(OUT/(name.lower()+'.png')); bpy.ops.render.render(write_still=True)
print('VANGUARD_BUILD_OK',OUT)
