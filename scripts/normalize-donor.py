"""Normalize deform weights proportionally and verify evaluated deformation.

Run on a saved donor copy with Blender --background INPUT --disable-autoexec
--python-exit-code 1 --python scripts/normalize-donor.py -- OUTPUT REPORT RIG MESH...
No influences are pruned and non-deforming vertex groups are left unchanged.
"""
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Matrix


def normalize(rig, meshes):
    if any(p.constraints for p in rig.pose.bones) or rig.animation_data:
        raise ValueError('Use a donor without animation or bone constraints')
    if any(o.find_armature() != rig for o in meshes):
        raise ValueError('Every named mesh must use the named donor rig')
    deform = {b.name for b in rig.data.bones if b.use_deform}
    rows = {}
    changed = 0
    for obj in meshes:
        mods = [m for m in obj.modifiers if m.type == 'ARMATURE']
        if len(mods) != 1 or mods[0].use_bone_envelopes or not mods[0].use_vertex_groups:
            raise ValueError('Expected vertex-group armature deformation only')
        rows[obj.name] = []
        for v in obj.data.vertices:
            weights = {g.group: g.weight for g in v.groups if obj.vertex_groups[g.group].name in deform}
            total = sum(weights.values())
            if not math.isfinite(total) or total <= 1e-8:
                raise ValueError(f'{obj.name}: unweighted vertex {v.index}')
            rows[obj.name].append((weights, total))
            changed += abs(total - 1) > 1e-5
    poses = {p.name: p.matrix_basis.copy() for p in rig.pose.bones}
    display = rig.data.pose_position
    rig.data.pose_position = 'POSE'
    def sample():
        bpy.context.view_layer.update()
        deps = bpy.context.evaluated_depsgraph_get()
        result = []
        for obj in meshes:
            ev = obj.evaluated_get(deps)
            mesh = ev.to_mesh()
            result.extend(obj.matrix_world @ v.co for v in mesh.vertices)
            ev.to_mesh_clear()
        return result
    def set_weights(normalized):
        for obj in meshes:
            for index, (weights, total) in enumerate(rows[obj.name]):
                for group, weight in weights.items():
                    obj.vertex_groups[group].add([index], weight / total if normalized and abs(total-1)>1e-5 else weight, 'REPLACE')
    # Each deform bone, three axes, and the unchanged pose. Evaluate the actual
    # Armature modifier, including Preserve Volume if the donor uses it.
    cases = [(None, None), *((n, axis) for n in sorted(deform) for axis in 'XYZ')]
    maximum = 0.0
    moving = 0
    rest_points = None
    try:
        for name, axis in cases:
            for p in rig.pose.bones:
                p.matrix_basis = poses[p.name]
            if name:
                rig.pose.bones[name].matrix_basis = poses[name] @ Matrix.Rotation(math.radians(23), 4, axis)
            set_weights(False)
            before = sample()
            if name is None:
                rest_points = before
            else:
                moving += max(((a-b).length for a,b in zip(before,rest_points)),default=0)>1e-7
            set_weights(True)
            after = sample()
            error = max(((a-b).length for a, b in zip(before, after)), default=0)
            if not math.isfinite(error) or error > 1e-5:
                raise ValueError(f'Normalization changes deformation: {name}/{axis}: {error} m')
            maximum = max(maximum, error)
    finally:
        for p in rig.pose.bones:
            p.matrix_basis = poses[p.name]
        rig.data.pose_position = display
        bpy.context.view_layer.update()
    if not moving:
        raise ValueError('No evaluated bone deformation was observed')
    return dict(changedVertices=changed, evaluatedPoses=len(cases), maxDeformationErrorM=maximum,
                movingPoseCases=moving, influenceRatiosPreserved=True, bonesAndRestGeometryUnchanged=True)


if __name__ == '__main__':
    output, report, rig_name, *mesh_names = sys.argv[sys.argv.index('--')+1:]
    if Path(output).resolve() == Path(bpy.data.filepath).resolve() or Path(output).exists():
        raise ValueError('Output must be a new file, separate from the input donor')
    result = normalize(bpy.data.objects[rig_name], [bpy.data.objects[n] for n in mesh_names])
    bpy.ops.wm.save_as_mainfile(filepath=str(Path(output).resolve()), compress=True)
    Path(report).write_text(json.dumps(result, indent=2), encoding='utf-8')
    print('DONOR_NORMALIZED', json.dumps(result))
