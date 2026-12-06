import * as THREE from 'three';
import {PreviewAvatar} from './preview-avatar.mjs';
import {inspectSpringStructure,geometryOnly} from './spring-physics.mjs';

// Diagnostic only: identical motion with collider references enabled/disabled.
// This measures response, not cloth penetration or aesthetic quality.
export async function verifyCollisionMotion(bytes,{chains,walk,frames=240}={}){
 if(!Array.isArray(chains)||!chains.length||new Set(chains).size!==chains.length||!Number.isInteger(frames)||frames<2||frames>1800)throw Error('Specify unique target chains and 2–1800 frames');
 const structure=inspectSpringStructure(bytes),json=structure.json;
 const selected=structure.chains.filter(c=>chains.includes(c.name));
 if(selected.length!==chains.length)throw Error('Target spring chain is missing');
 const report={frames,seconds:frames/60,chains,scope:'collision response only; no cloth intersection or visual pass',scenarios:{}};
 for(const scenario of [...(walk?['walk']:[]),'left_leg_lift','right_leg_lift','splay']){
  const baseline=[];report.scenarios[scenario]={};
  for(const enabled of [false,true]){
   const doc=structuredClone(json);
   if(!enabled)for(const s of doc.extensions.VRMC_springBone.springs)s.colliderGroups=[];
   const avatar=new PreviewAvatar({scene:new THREE.Scene()});avatar.setActive(true);
   const stats={corrections:0,framesWithCorrection:0,framesAfterStartWithCorrection:0,maxCorrectionM:0,maxVertexDifferenceM:0,finite:true};
   try{
    await avatar.loadVRM(new File([geometryOnly(bytes,doc)],'collision-check.vrm'));
    const parser=avatar.resources.parser,bones=new Set();
    for(const c of selected)for(const n of c.rotating)bones.add(await parser.getDependency('node',n));
    let contact=false;
    for(const joint of avatar.springManager.joints){
     if(!bones.has(joint.bone))continue;
     const original=joint._collision;
     if(typeof original!=='function')throw Error('Installed runtime does not expose the inspected collision hook');
     joint._collision=function(point){const before=point.clone();original.call(this,point);const d=point.distanceTo(before);if(d>1e-9){stats.corrections++;contact=true;stats.maxCorrectionM=Math.max(stats.maxCorrectionM,d);}};
    }
    const belongs=b=>{for(let n=b;n;n=n.parent)if(bones.has(n))return true;return false;};
    const samples=[];
    for(const mesh of avatar.model.getObjectsByProperty('isSkinnedMesh',true)){
     const p=mesh.geometry.attributes.position,skin=mesh.geometry.attributes.skinIndex,w=mesh.geometry.attributes.skinWeight;
     for(let i=0;i<p.count;i+=Math.max(1,Math.ceil(p.count/256))){
      if([0,1,2,3].some(c=>w.getComponent(i,c)>1e-6&&belongs(mesh.skeleton.bones[skin.getComponent(i,c)])))samples.push([mesh,i]);
     }
    }
    if(!samples.length)throw Error('No sampled skin responds to the selected chains');
    if(scenario==='walk'){await avatar.loadVRMA(new File([walk],'walk.vrma'));avatar.play();}
    for(let f=0;f<frames;f++){
     if(scenario!=='walk'){
      const amount=Math.sin(Math.PI*f/(frames-1)),h=avatar.vrm.humanoid;
      for(const side of ['left','right']){
       const upper=h.getNormalizedBoneNode(side+'UpperLeg'),lower=h.getNormalizedBoneNode(side+'LowerLeg');
       if(!upper||!lower)throw Error('Leg humanoid mapping is missing');
       upper.quaternion.identity();lower.quaternion.identity();
       if(scenario===side+'_leg_lift'){upper.rotation.x=-Math.PI/3*amount;lower.rotation.x=Math.PI/3*amount;}
       if(scenario==='splay')upper.rotation.z=(side==='left'?1:-1)*Math.PI/6*amount;
      }
     }
     contact=false;avatar.tick(1/60);avatar.model.updateMatrixWorld(true);
     if(contact){stats.framesWithCorrection++;if(f)stats.framesAfterStartWithCorrection++;}
     const points=samples.map(([m,i])=>{const p=new THREE.Vector3().fromBufferAttribute(m.geometry.attributes.position,i);m.applyBoneTransform(i,p);return p.applyMatrix4(m.matrixWorld);});
     stats.finite&&=points.every(p=>p.toArray().every(Number.isFinite));
     if(!enabled)baseline.push(points);else points.forEach((p,i)=>{stats.maxVertexDifferenceM=Math.max(stats.maxVertexDifferenceM,p.distanceTo(baseline[f][i]));});
    }
    if(!stats.finite)throw Error('Non-finite collision result');
    report.scenarios[scenario][enabled?'on':'off']=stats;
   }finally{avatar.dispose();}
  }
 }
 return report;
}
