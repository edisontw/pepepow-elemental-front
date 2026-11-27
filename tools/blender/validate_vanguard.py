"""Small dependency-free GLB contract check. No simulation/worldgen tests.

python tools/blender/validate_vanguard.py [path/to/unit-vanguard.glb]
"""
import json
import math
from pathlib import Path
import struct
import sys


def validate(path):
    raw = Path(path).read_bytes()
    assert raw[:4] == b'glTF' and struct.unpack_from('<II', raw, 4) == (2, len(raw))
    length, kind = struct.unpack_from('<II', raw, 12)
    assert kind == 0x4E4F534A
    doc = json.loads(raw[20:20+length])
    bin_length, bin_kind = struct.unpack_from('<II', raw, 20+length)
    assert bin_kind == 0x004E4942
    binary = raw[28+length:28+length+bin_length]
    assert all('uri' not in b for b in doc['buffers']), 'GLB must be self-contained'
    assert all('bufferView' in i for i in doc.get('images', []))

    def values(index):
        a = doc['accessors'][index]
        fmt, width = {5121:('B',1),5123:('H',2),5125:('I',4),5126:('f',4)}[a['componentType']]
        count = {'SCALAR':1,'VEC2':2,'VEC3':3,'VEC4':4,'MAT4':16}[a['type']]
        view = doc['bufferViews'][a['bufferView']]
        offset = view.get('byteOffset',0)+a.get('byteOffset',0)
        stride = view.get('byteStride',width*count)
        assert offset+(a['count']-1)*stride+width*count <= len(binary)
        data = [struct.unpack_from('<'+fmt*count,binary,offset+i*stride) for i in range(a['count'])]
        assert all(math.isfinite(v) for row in data for v in row)
        return data

    nodes = doc['nodes']
    names = {n['name']:i for i,n in enumerate(nodes) if 'name' in n}
    assert 'ModelRoot' in names and 'WeaponTip' in names
    root = nodes[names['ModelRoot']]
    assert root.get('translation',[0,0,0]) == [0,0,0]
    assert root.get('rotation',[0,0,0,1]) == [0,0,0,1]
    assert root.get('scale',[1,1,1]) == [1,1,1]
    assert len(doc['skins']) == 1 and len(doc['skins'][0]['joints']) <= 24
    skin = doc['skins'][0]
    assert len(values(skin['inverseBindMatrices'])) == len(skin['joints'])
    joint_roots = set(skin['joints']) - {c for i in skin['joints'] for c in nodes[i].get('children',[])}
    assert len(joint_roots) == 1, 'One skeleton root required'
    assert {m['name'] for m in doc['materials']} == {'SURFACE','TEAM'}
    team = next(m for m in doc['materials'] if m['name']=='TEAM')
    assert team['pbrMetallicRoughness'].get('baseColorFactor',[1,1,1,1]) == [1,1,1,1]
    assert all(not any(m.get('emissiveFactor',[0,0,0])) for m in doc['materials'])
    primitives = [p for m in doc['meshes'] for p in m['primitives']]
    assert len(primitives) == 2, 'Ordinary infantry draw budget'
    triangles = 0
    blended = 0
    for p in primitives:
        a = p['attributes']
        assert {'POSITION','NORMAL','TEXCOORD_0','JOINTS_0','WEIGHTS_0'} <= set(a)
        positions = values(a['POSITION'])
        weights = values(a['WEIGHTS_0']); joints = values(a['JOINTS_0'])
        assert len(weights) == len(joints) == len(positions)
        for ws, js in zip(weights,joints):
            assert abs(sum(ws)-1) < .0001 and min(ws) >= 0
            assert max(js) < len(skin['joints'])
            blended += sum(v>.001 for v in ws)>1
        indices = values(p['indices'])
        assert max(i[0] for i in indices) < len(positions)
        triangles += len(indices)//3
    assert blended > 0, 'Actual deforming skin required'
    assert triangles <= 8000 and len(raw) <= 2*1024*1024
    clips = {a['name']:a for a in doc['animations']}
    assert set(clips) == {'Idle','Move','Attack','Hit','Death'}
    durations = {}
    for name,clip in clips.items():
        moving_channels = 0
        for channel in clip['channels']:
            target = channel['target']; sampler = clip['samplers'][channel['sampler']]
            times = [v[0] for v in values(sampler['input'])]
            assert all(b>a for a,b in zip(times,times[1:]))
            durations[name] = max(durations.get(name,0),times[-1])
            samples = values(sampler['output'])
            assert len(samples) == len(times), 'Expected sampled LINEAR tracks'
            delta = max(max(abs(a-b) for a,b in zip(samples[0],s)) for s in samples)
            moving_channels += delta>.00001
            if target['node'] in joint_roots or target['node']==names['ModelRoot']:
                assert delta < .00001, 'Skeleton/model root motion prohibited'
            if target['node']==names['Pelvis'] and target['path']=='translation':
                # Blender local Y aligns with vertical on the exported joint.
                assert all(abs(s[0]-samples[0][0])<.00001 and abs(s[2]-samples[0][2])<.00001 for s in samples)
            if name in ('Idle','Move'):
                assert max(abs(a-b) for a,b in zip(samples[0],samples[-1])) < .0001, 'Loop seam'
        assert moving_channels > 0, name+' must actually animate'
    assert durations['Death'] <= .75, 'Must collapse before renderer cleanup'
    result = {'bytes':len(raw),'triangles':triangles,'primitives':len(primitives),
              'joints':len(skin['joints']),'blendedVertices':blended,'clipsSeconds':durations,
              'rootMotion':False,'result':'PASS'}
    print(json.dumps(result,indent=2))
    return result


if __name__ == '__main__':
    validate(sys.argv[1] if len(sys.argv)>1 else Path(__file__).resolve().parents[2]/'build/vanguard/unit-vanguard.glb')
