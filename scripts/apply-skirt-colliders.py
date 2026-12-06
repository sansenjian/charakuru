"""Apply an observed skirt plan to an existing spring rig in a saved copy.

blender -b INPUT --disable-autoexec --python-exit-code 1 --python SCRIPT -- CONFIG
CONFIG supplies explicit chain/joint/leg ownership and model-sized parameters.
"""
import bpy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import uuid
from mathutils import Matrix, Vector


def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m


def apply(config):
    root=Path(__file__).resolve().parents[1]
    planner=load('skirt_planner',root/'scripts/plan-skirt-colliders.py')
    keep=load('skirt_preservation',root/'skills/avatar-weight-transfer/scripts/replace_body.py')
    audit=load('skirt_audit',root/'scripts/spring-setup.py')
    rig=bpy.data.objects[config['armature']];audit.enable_vrm();audit.audit(rig)
    if rig.get('charakit_skirt_colliders_v1'):
        raise ValueError('This plan is already applied; start another trial from the saved baseline')
    if any(abs(p.matrix_basis[i][j]-float(i==j))>1e-5 for p in rig.pose.bones for i in range(4) for j in range(4)):
        raise ValueError('Sample the model at rest')
    sb=rig.data.vrm_addon_extension.spring_bone1
    springs={s.vrm_name:s for s in sb.springs}
    chains=config['chains'];names=[c['name'] for c in chains]
    if not names or len(set(names))!=len(names) or any(n not in springs for n in names):
        raise ValueError('Specify unique existing skirt chains')
    straps=config.get('straps',[])
    if len(set(straps))!=len(straps) or set(straps)&set(names) or any(n not in springs for n in straps):
        raise ValueError('Specify separate existing strap chains')
    # Convert Blender Z-up world to the planner's glTF Y-up world. Every parent
    # transform and point uses this same mapping; no raw bone-local axis swap.
    to_gltf=Matrix(((1,0,0,0),(0,0,1,0),(0,-1,0,0),(0,0,0,1)))
    from_gltf=to_gltf.inverted()
    def point(name):return list(to_gltf@rig.matrix_world@rig.data.bones[name].head_local)
    legs={}
    for index,side in enumerate(('left','right')):
        upper,lower=config['legs'][side]
        if upper not in rig.data.bones or lower not in rig.data.bones or rig.data.bones[upper] not in rig.data.bones[lower].parent_recursive:
            raise ValueError('Leg landmarks must be an upper/lower chain')
        parent=to_gltf@rig.matrix_world@rig.pose.bones[upper].matrix
        legs[side]=dict(node=index,upperWorld=point(upper),lowerWorld=point(lower),parentWorld=[list(row) for row in parent])
    sampled=[]
    for c in chains:
        bones=[j.node.bone_name for j in springs[c['name']].joints]
        if c['mid'] not in bones or c['end'] not in bones or bones.index(c['end'])!=bones.index(c['mid'])+1:
            raise ValueError('Choose consecutive registered joints for each wall')
        sampled.append(dict(id=c['name'],midWorld=point(c['mid']),endWorld=point(c['end']),owners=c['owners']))
    params=config['parameters']
    for c in chains:
        hit=next(j.hit_radius for j in springs[c['name']].joints if j.node.bone_name==c['mid'])
        if abs(hit-params['hitRadius'])>1e-6:
            raise ValueError('Plan hitRadius must match the selected joint; set reviewed physics first')
    plan=planner.build_plan(dict(schemaVersion=1,sourceSha256=hashlib.sha256(Path(bpy.data.filepath).read_bytes()).hexdigest(),
        coordinateSystem='gltf-world-y-up-m',bodyAxis=dict(origin=list(to_gltf@Vector(config['body_origin'])),up=[0,1,0]),
        parameters=params,legs=legs,chains=sampled))
    meshes=audit.meshes_for_rig(rig)
    before={o.name:keep.mesh_signature(o) for o in meshes};materials=keep.material_signature(meshes)
    other={n:keep.digest(keep.rna(s)) for n,s in springs.items() if n not in set(names+straps)}
    bones=keep.digest([(b.name,list(b.head_local),list(b.tail_local),b.parent.name if b.parent else None,[list(r) for r in b.matrix_local]) for b in rig.data.bones])
    def collider(c):
        shape=c.shape.capsule if c.shape_type==c.SHAPE_TYPE_CAPSULE.identifier else c.shape.sphere
        return dict(uuid=c.uuid,bone=c.node.bone_name,type=c.shape_type,offset=list(shape.offset),
                    tail=list(shape.tail) if hasattr(shape,'tail') else None,radius=shape.radius)
    existing=keep.digest([collider(c) for c in sb.colliders]);old_count=len(sb.colliders)
    ids=[]
    for item in plan['colliders']:
        c=sb.colliders.add();c.uuid=uuid.uuid4().hex;c.node.bone_name=config['legs'][item['owner']][0]
        capsule='tail' in item['world'];c.shape_type=c.SHAPE_TYPE_CAPSULE.identifier if capsule else c.SHAPE_TYPE_SPHERE.identifier
        c.reset_bpy_object(bpy.context,rig)
        shape=c.shape.capsule if capsule else c.shape.sphere
        parent=rig.matrix_world@rig.pose.bones[c.node.bone_name].matrix
        shape.offset=parent.inverted()@from_gltf@Vector(item['world']['offset'])
        if capsule:shape.tail=parent.inverted()@from_gltf@Vector(item['world']['tail'])
        shape.radius=item['world']['radius'];ids.append(c.uuid)
        for field in ('offset','tail') if capsule else ('offset',):
            if (parent@Vector(getattr(shape,field))-from_gltf@Vector(item['world'][field])).length>1e-6:
                raise ValueError('Collider coordinate roundtrip failed')
    groups={}
    for item in plan['groups']:
        g=sb.collider_groups.add();g.uuid=uuid.uuid4().hex;g.vrm_name='Skirt/'+item['id']
        for index in item['colliders']:g.colliders.add().collider_uuid=ids[index]
        groups[item['id']]=g.uuid
    for binding in plan['chainBindings']:
        s=springs[binding['chainId']];s.collider_groups.clear()
        for group in binding['groups']:s.collider_groups.add().collider_group_uuid=groups[group]
    for name in straps:springs[name].collider_groups.add().collider_group_uuid=groups['legs']
    if before!={o.name:keep.mesh_signature(o) for o in meshes} or materials!=keep.material_signature(meshes):
        raise ValueError('Protected mesh/material data changed')
    if other!={n:keep.digest(keep.rna(springs[n])) for n in other}:
        raise ValueError('Unrelated spring changed')
    if bones!=keep.digest([(b.name,list(b.head_local),list(b.tail_local),b.parent.name if b.parent else None,[list(r) for r in b.matrix_local]) for b in rig.data.bones]):
        raise ValueError('Bone geometry changed')
    if existing!=keep.digest([collider(c) for c in list(sb.colliders)[:old_count]]):
        raise ValueError('Existing collider changed')
    audit.audit(rig)
    rig['charakit_skirt_colliders_v1']=json.dumps(dict(colliders=ids,groups=groups,chains=names))
    return dict(addedColliders=len(ids),preservedColliders=old_count,chains=names,straps=straps,plan=plan,protectedDataUnchanged=True)


if __name__=='__main__':
    config=json.loads(Path(sys.argv[sys.argv.index('--')+1]).read_text(encoding='utf-8'))
    out=Path(config['output_blend']).resolve()
    if out.exists() or out==Path(bpy.data.filepath).resolve():raise ValueError('Choose a new output file')
    report=apply(config)
    bpy.ops.wm.save_as_mainfile(filepath=str(out))
    out.with_suffix('.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('SKIRT_COLLIDERS_APPLIED',report['addedColliders'])
