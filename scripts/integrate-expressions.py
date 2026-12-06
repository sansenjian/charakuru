"""Validate an authored full avatar against its source and bind integrated VRM expressions.
Runs only in an isolated background Blender. Never edits the input Blend.
"""
import bpy, sys, json, hashlib, math, importlib.util
from pathlib import Path

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def rna(value, depth=0):
    if depth>12: raise ValueError('Unexpected nested avatar property')
    if isinstance(value,bpy.types.ID): return {'id':value.name_full,'type':value.bl_rna.identifier}
    if hasattr(value,'bl_rna'):
        result={}
        for p in value.bl_rna.properties:
            if p.identifier in {'rna_type','name_full'} or p.is_readonly and p.type not in {'POINTER','COLLECTION'}: continue
            v=getattr(value,p.identifier)
            if p.type=='COLLECTION': result[p.identifier]=[rna(x,depth+1) for x in v]
            elif p.type=='POINTER': result[p.identifier]=rna(v,depth+1) if v else None
            elif getattr(p,'is_array',False): result[p.identifier]=list(v)
            elif isinstance(v,(str,bool,int,float)): result[p.identifier]=v
        return result
    return str(value)

def image_signature(image):
    if image.packed_file: return hashlib.sha256(bytes(image.packed_file.data)).hexdigest()
    if image.source=='GENERATED': return digest(list(image.pixels))
    p=Path(bpy.path.abspath(image.filepath))
    if not p.is_file(): raise ValueError('Missing used texture: '+image.name)
    return hashlib.sha256(p.read_bytes()).hexdigest()

def material_signature(m):
    if m is None:return None
    nodes=[]
    if m.node_tree:
        for n in m.node_tree.nodes:
            nodes.append([n.name,n.bl_idname,[(i.identifier,list(i.default_value) if hasattr(i.default_value,'__len__') and not isinstance(i.default_value,str) else i.default_value) for i in n.inputs if hasattr(i,'default_value') and not isinstance(i.default_value,bpy.types.ID)],image_signature(n.image) if n.type=='TEX_IMAGE' and n.image else None])
    return digest([m.diffuse_color[:],m.surface_render_method if hasattr(m,'surface_render_method') else '',rna(m.vrm_addon_extension) if hasattr(m,'vrm_addon_extension') else None,nodes,[(l.from_node.name,l.from_socket.identifier,l.to_node.name,l.to_socket.identifier) for l in m.node_tree.links] if m.node_tree else []])

def snapshot(names=None):
    result={'meshes':{},'rigs':{}}
    for o in bpy.context.scene.objects:
        if names is not None and o.name not in names:continue
        if o.type=='ARMATURE':
            x=o.data.vrm_addon_extension
            result['rigs'][o.name]={'bones':digest([(b.name,b.parent.name if b.parent else None,[list(row) for row in b.matrix_local],b.head_local[:],b.tail_local[:],b.use_deform) for b in o.data.bones]),'pose':digest([(b.name,b.location[:],b.rotation_quaternion[:],b.scale[:], [list(row) for row in b.matrix_basis]) for b in o.pose.bones]),'humanoid':rna(x.vrm1.humanoid),'springs':{'springs':[rna(s) for s in x.spring_bone1.springs],'colliderGroups':[rna(g) for g in x.spring_bone1.collider_groups],'colliders':[{'node':rna(c.node),'type':c.shape_type,'shape':rna(c.shape.capsule if c.shape_type=='Capsule' else c.shape.sphere),'object':c.bpy_object.name if c.bpy_object else None} for c in x.spring_bone1.colliders]},'matrix':[list(row) for row in o.matrix_world]}
        if o.type!='MESH':continue
        m=o.data;keys=m.shape_keys.key_blocks if m.shape_keys else [];basis=keys[0].data if keys else m.vertices
        faces=[digest([list(p.vertices),p.material_index,p.use_smooth,[[list(layer.data[i].uv) for i in p.loop_indices] for layer in m.uv_layers]]) for p in m.polygons]
        result['meshes'][o.name]={'basis':digest([v.co[:] for v in basis]),'vertices':len(m.vertices),'faces':faces,'uvLayers':[l.name for l in m.uv_layers], 'weights':digest([(v.index,[(o.vertex_groups[g.group].name,g.weight) for g in v.groups]) for v in m.vertices]),'materials':[material_signature(s.material) for s in o.material_slots],'matrix':[list(row) for row in o.matrix_world],'parent':o.parent.name if o.parent else None,'parentType':o.parent_type,'parentBone':o.parent_bone,'modifiers':[rna(x) for x in o.modifiers], 'keys':{k.name:digest([v.co[:] for v in k.data]) for k in keys}}
    return result

def valid_expressions():
    result={}
    for rig in (o for o in bpy.context.scene.objects if o.type=='ARMATURE'):
        expr=rig.data.vrm_addon_extension.vrm1.expressions
        items=[('preset:'+p.identifier,getattr(expr.preset,p.identifier)) for p in expr.preset.bl_rna.properties if p.type=='POINTER' and p.identifier!='rna_type']+[('custom:'+c.custom_name,c) for c in expr.custom]
        for name,ex in items:
            binds=[]
            for b in ex.morph_target_binds:
                o=bpy.data.objects.get(b.node.mesh_object_name)
                if o and o.type=='MESH' and o.data.shape_keys and b.index in o.data.shape_keys.key_blocks:binds.append((o.name,b.index,b.weight))
            colors=[rna(b) for b in ex.material_color_binds]
            textures=[rna(b) for b in ex.texture_transform_binds]
            if binds or colors or textures:
                key=rig.name+':'+name
                if key in result:raise ValueError('Duplicate valid Expression name: '+name)
                result[key]={'morphs':sorted(binds),'colors':colors,'textures':textures,'binary':ex.is_binary,'overrides':[ex.override_blink,ex.override_mouth,ex.override_look_at]}
    return result

def verify_mesh_preservation(before,after,keys):
    targets={b['object'] for items in keys.values() for b in items};changes={}
    for name,old in before['meshes'].items():
        new=after['meshes'].get(name)
        if not new:raise ValueError('Missing original object: '+name)
        editable=name in targets
        allowed={b['key'] for items in keys.values() for b in items if b['object']==name}
        for k in old:
            if k=='keys':continue
            if editable and k in {'basis','vertices','faces','uvLayers'}:continue
            if editable and k=='weights' and old['vertices']!=new['vertices']:continue
            if old[k]!=new[k]:raise ValueError('Preservation mismatch: '+name+'.'+k)
        for k,h in old['keys'].items():
            if editable and (k==next(iter(old['keys']),None) or k in allowed):continue
            if new['keys'].get(k)!=h:raise ValueError('Changed existing shape key: '+name+'.'+k)
        additions=set(new['keys'])-set(old['keys'])-{next(iter(new['keys']),None)}
        if additions-allowed:raise ValueError('Unregistered shape keys: '+name)
        if editable:
            obj=bpy.data.objects[name];mesh=obj.data
            if not mesh.vertices or not mesh.polygons:raise ValueError('Empty expression mesh: '+name)
            if any(not all(math.isfinite(x) for x in v.co) for v in mesh.vertices):raise ValueError('Nonfinite expression geometry: '+name)
            if any(not math.isfinite(g.weight) or not 0<=g.weight<=1 for v in mesh.vertices for g in v.groups):raise ValueError('Invalid expression weights: '+name)
            if any(not all(math.isfinite(x) for x in item.uv) for layer in mesh.uv_layers for item in layer.data):raise ValueError('Nonfinite expression UV: '+name)
            changes[name]={'changedFields':[k for k in old if old[k]!=new[k]],'verticesBefore':old['vertices'],'verticesAfter':new['vertices'],'facesBefore':len(old['faces']),'facesAfter':len(new['faces'])}
    return changes

def main(config):
    cfg=json.loads(Path(config).read_text(encoding='utf-8-sig'))
    helper=Path(__file__).with_name('mtoon-export.py');spec=importlib.util.spec_from_file_location('mtoon',helper);api=importlib.util.module_from_spec(spec);spec.loader.exec_module(api);api.enable_vrm()
    bpy.ops.wm.open_mainfile(filepath=cfg['source'],load_ui=False)
    baseline_expressions=valid_expressions()
    before=snapshot();baseline_names=set(before['meshes'])|set(before['rigs'])
    bpy.ops.wm.open_mainfile(filepath=cfg['authored'],load_ui=False)
    after=snapshot(baseline_names)
    authored_expressions=valid_expressions()
    for name,expression in baseline_expressions.items():
        if authored_expressions.get(name)!=expression:raise ValueError('Existing valid Expression was changed or removed: '+name)
    Path(cfg['report']+'.snapshots.json').write_text(json.dumps({'before':before,'after':after},ensure_ascii=False),encoding='utf8')
    if before['rigs']!=after['rigs']: raise ValueError('Rig/rest pose/physics differs from the current source; integrate changes explicitly instead of replacing it')
    changes=verify_mesh_preservation(before,after,cfg['keys'])
    if len(before['rigs'])!=1:raise ValueError('Use one humanoid rig')
    rig=bpy.data.objects[next(iter(before['rigs']))]
    def belongs(o):
        return o.parent==rig or any(m.type=='ARMATURE' and m.object==rig for m in o.modifiers)
    if any(o.type=='MESH' and belongs(o) and o.name not in before['meshes'] for o in bpy.context.scene.objects):raise ValueError('Unexpected rigged mesh in authored avatar')
    expr=rig.data.vrm_addon_extension.vrm1.expressions
    def valid(b):
        o=bpy.data.objects.get(b.node.mesh_object_name)
        return bool(o and o.type=='MESH' and o.data.shape_keys and b.index in o.data.shape_keys.key_blocks)
    all_expr=[getattr(expr.preset,p.identifier) for p in expr.preset.bl_rna.properties if p.type=='POINTER' and p.identifier!='rna_type']+list(expr.custom)
    invalid=0
    for ex in all_expr:
        binds=ex.morph_target_binds;seen={}
        for i in reversed(range(len(binds))):
            b=binds[i];key=(b.node.mesh_object_name,b.index)
            if not valid(b):binds.remove(i);invalid+=1;continue
            if key in seen:
                total=b.weight+seen[key].weight
                if total>1.000001:raise ValueError('Duplicate valid bindings exceed full strength; review before integration')
                seen[key].weight=total;binds.remove(i);invalid+=1
            else:seen[key]=b
    mapping=cfg['mapping'];bound=[]
    for item in mapping:
        if item['kind']=='preset':ex=getattr(expr.preset,item['blenderName'])
        else:
            custom=next((c for c in expr.custom if c.custom_name==item['name']),None)
            if custom is None:custom=expr.custom.add();custom.custom_name=item['name']
            ex=custom
        desired=[]
        for key,weight in item['keys'].items():
            for b in cfg['keys'][key]:
                o=bpy.data.objects.get(b['object']);k=o.data.shape_keys.key_blocks.get(b['key']) if o and o.type=='MESH' and o.data.shape_keys else None
                if not k or len(k.data)!=len(o.data.vertices) or any(not all(math.isfinite(v) for v in p.co) for p in k.data):raise ValueError('Invalid authored target: '+str(b))
                desired.append((o.name,k.name,weight))
        existing=[(b.node.mesh_object_name,b.index,b.weight) for b in ex.morph_target_binds]
        if existing and sorted(existing)!=sorted(desired):raise ValueError('Existing valid Expression conflicts: '+item['name'])
        if not existing:
            for mesh,key,weight in desired:
                b=ex.morph_target_binds.add();b.node.mesh_object_name=mesh;b.index=key;b.weight=weight
        ex.is_binary=False;ex.override_blink=item['overrideBlink'];ex.override_mouth=item['overrideMouth'];ex.override_look_at=item['overrideLookAt']
        bound.append({'expression':item['name'],'kind':item['kind'],'bindings':desired})
    for o in bpy.context.scene.objects:
        if o.type=='MESH' and o.data.shape_keys:
            for k in o.data.shape_keys.key_blocks:k.value=0
    if bpy.data.libraries:raise ValueError('Linked libraries must be made local before integration')
    bpy.ops.file.pack_all()
    meta=rig.data.vrm_addon_extension.vrm1.meta
    if not meta.vrm_name:meta.vrm_name='Motion review'
    if not meta.authors:meta.authors.add().value='__CHARAKIT_REVIEW__'
    if meta.version in {'undefined','None','null'}:meta.version=''
    bpy.ops.wm.save_as_mainfile(filepath=cfg['blend'],check_existing=False)
    bpy.ops.object.select_all(action='DESELECT')
    for name in baseline_names:
        o=bpy.data.objects[name]
        if o.type in {'MESH','ARMATURE'} and not o.hide_render:o.hide_set(False);o.select_set(True)
    bpy.context.view_layer.objects.active=rig
    result=bpy.ops.export_scene.vrm(filepath=cfg['vrm'],armature_object_name=rig.name,export_only_selections=True,export_invisibles=False,use_addon_preferences=False)
    if 'FINISHED' not in result:raise ValueError('VRM export failed')
    api.inspect_vrm(Path(cfg['vrm']))
    bpy.ops.export_scene.fbx(filepath=cfg['fbx'],use_selection=True,object_types={'ARMATURE','MESH'},add_leaf_bones=False,bake_anim=False,path_mode='COPY',embed_textures=True)
    Path(cfg['report']).write_text(json.dumps({'preserved':True,'editedMeshes':changes,'rigs':len(before['rigs']),'meshCount':len(before['meshes']),'invalidBindingsRemoved':invalid,'mapping':bound,'sourceSha256':hashlib.sha256(Path(cfg['source']).read_bytes()).hexdigest(),'authoredSha256':hashlib.sha256(Path(cfg['authored']).read_bytes()).hexdigest()},ensure_ascii=False,indent=2),encoding='utf8')

if __name__=='__main__':main(sys.argv[sys.argv.index('--')+1])
