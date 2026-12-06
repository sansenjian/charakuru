"""Replace only an explicitly mapped body in a finished Blender working copy.

The replacement must have been rebuilt from the saved original rig guide and
finished with body_finish.py. Preserve the original scene's materials, spring
chains, weights, collider world positions and metadata. Never reimport its FBX.
"""
import bpy
import hashlib
import json
from pathlib import Path
import sys
from mathutils import Matrix, Vector


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()


def rna(obj, depth=0):
    if depth>16:return None
    result={}
    for p in obj.bl_rna.properties:
        if p.identifier=='rna_type' or p.is_readonly and p.type not in {'POINTER','COLLECTION'}:continue
        v=getattr(obj,p.identifier)
        if p.type=='POINTER':result[p.identifier]=({'id':v.name_full} if isinstance(v,bpy.types.ID) else rna(v,depth+1)) if v else None
        elif p.type=='COLLECTION':result[p.identifier]=[rna(x,depth+1) for x in v]
        elif getattr(p,'is_array',False):result[p.identifier]=list(v)
        elif isinstance(v,(str,int,float,bool)) or v is None:result[p.identifier]=v
    return result


def mesh_signature(obj, body_bones=None):
    body_bones=set(body_bones or [])
    return digest(dict(vertices=None if body_bones else [list(v.co) for v in obj.data.vertices],
        faces=[list(p.vertices) for p in obj.data.polygons],edges=[list(e.vertices) for e in obj.data.edges],
        uv=[[list(d.uv) for d in l.data] for l in obj.data.uv_layers],materials=[m.name for m in obj.data.materials],
        assignments=[p.material_index for p in obj.data.polygons],
        weights=[{obj.vertex_groups[g.group].name:g.weight for g in v.groups if obj.vertex_groups[g.group].name not in body_bones} for v in obj.data.vertices]))


def material_signature(meshes):
    def node(n):
        values={}
        for p in n.bl_rna.properties:
            if p.type in {'POINTER','COLLECTION'} or p.identifier=='rna_type':continue
            v=getattr(n,p.identifier)
            if getattr(p,'is_array',False):values[p.identifier]=list(v)
            elif isinstance(v,(str,int,float,bool)):values[p.identifier]=v
        return dict(properties=values,image=getattr(getattr(n,'image',None),'name',None),
            inputs=[(s.identifier,list(s.default_value) if hasattr(s.default_value,'__len__') and not isinstance(s.default_value,str) else s.default_value)
                    for s in n.inputs if hasattr(s,'default_value') and not isinstance(s.default_value,bpy.types.ID)])
    return digest({m.name:dict(vrm=rna(m.vrm_addon_extension),nodes=[node(n) for n in m.node_tree.nodes] if m.use_nodes else [],
        links=[(l.from_node.name,l.from_socket.identifier,l.to_node.name,l.to_socket.identifier) for l in m.node_tree.links] if m.use_nodes else [])
        for m in {m for o in meshes for m in o.data.materials if m}})


def replace(config):
    rig=bpy.data.objects[config['armature']]
    if rig.type!='ARMATURE' or rig.animation_data or rig.constraints or any(p.constraints for p in rig.pose.bones):
        raise ValueError('Use an unanimated unconstrained saved rest scene')
    if any(abs(p.matrix_basis[i][j]-float(i==j))>1e-5 for p in rig.pose.bones for i in range(4) for j in range(4)):
        raise ValueError('Return the finished rig to rest before replacing body weights')
    rig.data.pose_position='POSE';bpy.context.view_layer.update()
    mesh_map=config['meshes']
    meshes=[o for o in bpy.context.scene.objects if o.type=='MESH' and o.find_armature()==rig]
    originals={n:bpy.data.objects[n] for n in mesh_map}
    if not originals or any(o not in meshes or o.data.shape_keys for o in originals.values()):
        raise ValueError('Explicit bound neutral body meshes are required')
    from_path=Path(config['replacement_blend']).resolve()
    with bpy.data.libraries.load(str(from_path),link=False) as (available,loaded):
        names=[config['replacement_armature'],*mesh_map.values()]
        if len(set(names))!=len(names) or any(n not in available.objects for n in names):
            raise ValueError('Replacement rig/mesh names must be unique and present')
        loaded.objects=names
    newrig,*newmeshes=loaded.objects
    for o in loaded.objects:bpy.context.scene.collection.objects.link(o)
    bpy.context.view_layer.update()
    if not newrig.get('charakit_body_finished_v1'):
        raise ValueError('Finish the replacement body before merging')
    # Template bone names are stable across guide fitting. Renaming requires an
    # explicit complete mapping; never guess from proximity.
    mapping=config.get('bone_map',{b.name:b.name for b in newrig.data.bones})
    if set(mapping)!=set(newrig.data.bones.keys()) or len(set(mapping.values()))!=len(mapping):
        raise ValueError('Supply a complete one-to-one replacement bone map')
    body_bones=set(mapping.values());kept={b.name for b in rig.data.bones}-body_bones
    sb=rig.data.vrm_addon_extension.spring_bone1
    if any(j.node.bone_name in body_bones for s in sb.springs for j in s.joints):
        raise ValueError('Body replacement would overwrite a spring joint')
    newbones={mapping[b.name]:dict(head=rig.matrix_world.inverted()@newrig.matrix_world@b.head_local,
        tail=rig.matrix_world.inverted()@newrig.matrix_world@b.tail_local,
        z=rig.matrix_world.inverted().to_3x3()@newrig.matrix_world.to_3x3()@b.z_axis,
        parent=mapping[b.parent.name] if b.parent else None,connect=b.use_connect,deform=b.use_deform) for b in newrig.data.bones}
    kept_bones={n:dict(head=rig.data.bones[n].head_local.copy(),tail=rig.data.bones[n].tail_local.copy(),matrix=rig.data.bones[n].matrix_local.copy(),
        parent=rig.data.bones[n].parent.name if rig.data.bones[n].parent else None,connect=rig.data.bones[n].use_connect) for n in kept}
    replacements={}
    for (name,obj),new in zip(originals.items(),newmeshes):
        if new.find_armature()!=newrig or len(obj.data.vertices)!=len(new.data.vertices) or [list(p.vertices) for p in obj.data.polygons]!=[list(p.vertices) for p in new.data.polygons]:
            raise ValueError('Body topology/correspondence changed: '+name)
        replacements[name]=dict(coords=[obj.matrix_world.inverted()@new.matrix_world@v.co for v in new.data.vertices],
            weights=[{mapping[new.vertex_groups[g.group].name]:g.weight for g in v.groups if new.vertex_groups[g.group].name in mapping} for v in new.data.vertices])
    colliders=[]
    for c in sb.colliders:
        shape=c.shape.capsule if c.shape_type==c.SHAPE_TYPE_CAPSULE.identifier else c.shape.sphere
        parent=rig.matrix_world@rig.pose.bones[c.node.bone_name].matrix
        colliders.append((c,parent@Vector(shape.offset),parent@Vector(shape.tail) if hasattr(shape,'tail') else None,shape.radius))
    before={o.name:mesh_signature(o,body_bones if o.name in originals else None) for o in meshes}
    materials=material_signature(meshes)
    springs=digest(dict(springs=[rna(s) for s in sb.springs],groups=[rna(g) for g in sb.collider_groups]))
    plan=rig.get('charakit_spring_plan_v1')
    images={i.name:hashlib.sha256(bytes(i.packed_file.data)).hexdigest() for i in bpy.data.images if i.packed_file}
    bpy.ops.object.select_all(action='DESELECT');rig.hide_set(False);rig.select_set(True);bpy.context.view_layer.objects.active=rig
    mirror=rig.data.use_mirror_x;rig.data.use_mirror_x=False;bpy.ops.object.mode_set(mode='EDIT')
    for b in rig.data.edit_bones:b.use_connect=False
    for n,d in newbones.items():
        b=rig.data.edit_bones.get(n) or rig.data.edit_bones.new(n);b.head=d['head'];b.tail=d['tail'];b.align_roll(d['z']);b.use_deform=d['deform']
    for n,d in newbones.items():rig.data.edit_bones[n].parent=rig.data.edit_bones.get(d['parent']) if d['parent'] else None
    for n,d in kept_bones.items():
        b=rig.data.edit_bones[n];b.head=d['head'];b.tail=d['tail'];b.matrix=d['matrix'];b.parent=rig.data.edit_bones.get(d['parent']) if d['parent'] else None
    for n,d in {**newbones,**kept_bones}.items():rig.data.edit_bones[n].use_connect=d['connect']
    bpy.ops.object.mode_set(mode='OBJECT');rig.data.use_mirror_x=mirror
    for name,data in replacements.items():
        obj=originals[name]
        for group in list(obj.vertex_groups):
            if group.name in body_bones:obj.vertex_groups.remove(group)
        for i,row in enumerate(data['weights']):
            for n,w in row.items():(obj.vertex_groups.get(n) or obj.vertex_groups.new(name=n)).add([i],w,'REPLACE')
        for v,co in zip(obj.data.vertices,data['coords']):v.co=co
        obj.data.update()
    # Update mapped humanoid assignments only; retain metadata, expressions,
    # LookAt and all original material datablocks.
    human=newrig.data.vrm_addon_extension.vrm1.humanoid.human_bones
    target=rig.data.vrm_addon_extension.vrm1.humanoid.human_bones
    for prop in human.bl_rna.properties:
        if prop.type=='POINTER' and hasattr(getattr(human,prop.identifier,None),'node'):
            name=getattr(human,prop.identifier).node.bone_name
            if name in mapping:getattr(target,prop.identifier).node.bone_name=mapping[name]
    # Guide-based donor rigs may not have their Humanoid assignments initialized.
    if 'upperChest' in mapping:target.upper_chest.node.bone_name=mapping['upperChest']
    if newrig.get('charakit_rig_guide_v1'):
        rig['charakit_rig_guide_v1']=newrig['charakit_rig_guide_v1']
    rig['charakit_body_finished_v1']=True
    bpy.context.view_layer.update();error=0
    for c,world,tail,radius in colliders:
        shape=c.shape.capsule if tail is not None else c.shape.sphere
        parent=rig.matrix_world@rig.pose.bones[c.node.bone_name].matrix;inv=parent.inverted()
        shape.offset=inv@world
        if tail is not None:shape.tail=inv@tail
        shape.radius=radius
        error=max(error,(parent@Vector(shape.offset)-world).length)
        if tail is not None:error=max(error,(parent@Vector(shape.tail)-tail).length)
    for o in newmeshes+[newrig]:bpy.data.objects.remove(o,do_unlink=True)
    if before!={o.name:mesh_signature(o,body_bones if o.name in originals else None) for o in meshes} or materials!=material_signature(meshes):
        raise ValueError('Protected mesh/material data changed; discard this working copy')
    if springs!=digest(dict(springs=[rna(s) for s in sb.springs],groups=[rna(g) for g in sb.collider_groups])) or plan!=rig.get('charakit_spring_plan_v1'):
        raise ValueError('Spring settings or assignments changed')
    if images!={i.name:hashlib.sha256(bytes(i.packed_file.data)).hexdigest() for i in bpy.data.images if i.name in images} or error>1e-6:
        raise ValueError('Texture or collider placement changed')
    for n,d in kept_bones.items():
        b=rig.data.bones[n]
        if (b.head_local-d['head']).length>1e-6 or (b.tail_local-d['tail']).length>1e-6 or (b.parent.name if b.parent else None)!=d['parent'] or max(abs(b.matrix_local[i][j]-d['matrix'][i][j]) for i in range(4) for j in range(4))>1e-5:
            raise ValueError('Preserved spring bone changed: '+n)
    return dict(bodyBones=len(newbones),preservedOtherBones=len(kept),preservedColliders=len(colliders),preservedChains=len(sb.springs),
                maxColliderWorldErrorM=error,protectedMeshesMaterialsWeightsUVUnchanged=True)


if __name__=='__main__':
    config=json.loads(Path(sys.argv[sys.argv.index('--')+1]).read_text(encoding='utf-8'))
    output=Path(config['output_blend']).resolve()
    if output.exists() or output==Path(bpy.data.filepath).resolve():raise ValueError('Choose a new output file')
    result=replace(config)
    bpy.ops.wm.save_as_mainfile(filepath=str(output))
    output.with_suffix('.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print('BODY_REPLACED',json.dumps(result))
