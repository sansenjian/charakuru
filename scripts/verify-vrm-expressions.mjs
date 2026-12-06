import './verify-springs.mjs';
import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {inspectMToonVRM} from '../public/mtoon-vrm.mjs';
import {inspectPreviewGLTF} from '../public/preview-gltf.mjs';
export async function verifyVRMExpressions(bytes,{expected=[]}={}){
 inspectMToonVRM(bytes);const data=bytes.buffer.slice(bytes.byteOffset,bytes.byteOffset+bytes.byteLength),j=inspectPreviewGLTF(data,'vrm');
 const entries=Object.entries({...j.extensions.VRMC_vrm.expressions?.preset,...j.extensions.VRMC_vrm.expressions?.custom}).filter(([,e])=>e.morphTargetBinds?.length);
 if(!entries.length)throw Error('VRM has no bound morph expressions');
 for(const name of expected)if(!entries.some(([n])=>n===name))throw Error('Export lost an adopted Expression: '+name);
 for(const [name,e]of entries)for(const b of e.morphTargetBinds){const node=j.nodes?.[b.node],mesh=j.meshes?.[node?.mesh];if(!mesh||!Number.isInteger(b.index)||b.index<0||!Number.isFinite(b.weight)||b.weight<=0||b.weight>1||mesh.primitives.some(p=>!Number.isInteger(p.targets?.[b.index]?.POSITION)))throw Error('Invalid morph binding: '+name);}
 const THREE=await import('three'),{PreviewAvatar}=await import('../public/preview-avatar.mjs'),{geometryOnly}=await import('../public/spring-physics.mjs');
 const a=new PreviewAvatar({scene:new THREE.Scene()});a.setActive(true);
 try{
  await a.loadVRM(new File([geometryOnly(bytes,j)],'final-expressions.vrm'));a.setPhysics(false);
  const m=a.vrm.expressionManager,meshes=a.model.getObjectsByProperty('isMesh',true).filter(x=>x.morphTargetInfluences),values=()=>meshes.flatMap(x=>[...x.morphTargetInfluences]);
  const report={expressions:[],overrides:{},scope:'Final VRM runtime morph bindings, finite values and linear intermediate strengths; visual review remains required'};
  for(const [name,entry]of entries){
   const samples=[];
   for(const strength of [.5,1]){m.resetValues();m.setValue(name,strength);a.vrm.update(0);const v=values();if(!v.every(Number.isFinite)||strength===1&&!v.some(x=>x>0))throw Error('Expression has no runtime response: '+name);samples.push(v);}
   if(!entry.isBinary&&samples[0].some((x,i)=>Math.abs(x-samples[1][i]*.5)>1e-6))throw Error('Nonlinear intermediate response: '+name);
   let displacement=0;for(const mesh of meshes)for(let k=0;k<mesh.morphTargetInfluences.length;k++){const weight=mesh.morphTargetInfluences[k],target=mesh.geometry.morphAttributes.position?.[k],base=mesh.geometry.attributes.position;if(!weight||!target)continue;for(let i=0;i<target.count;i++){const d=new THREE.Vector3().fromBufferAttribute(target,i);if(!mesh.geometry.morphTargetsRelative)d.sub(new THREE.Vector3().fromBufferAttribute(base,i));if(!d.toArray().every(Number.isFinite))throw Error('Nonfinite morph');displacement=Math.max(displacement,d.length()*weight);}}
   if(displacement<=1e-8)throw Error('Expression targets contain no deformation: '+name);report.expressions.push({name,maxDisplacement:displacement,halfLinear:entry.isBinary?null:true});
  }
  for(const [procedural,custom,field]of [['blink','blink_smile','overrideBlink'],['aa','happy','overrideMouth']])if(entries.some(([n])=>n===custom)&&entries.some(([n])=>n===procedural)){
   m.resetValues();m.setValue(custom,1);a.vrm.update(0);const expected=values();m.setValue(procedural,1);a.vrm.update(0);if(values().some((v,i)=>Math.abs(v-expected[i])>1e-6))throw Error('Procedural expression is not overridden: '+custom);report.overrides[field]=true;
  }
  return report;
 }finally{a.dispose();}
}
if(process.argv[1]&&path.resolve(process.argv[1])===fileURLToPath(import.meta.url)){const [input,out]=process.argv.slice(2);const r=await verifyVRMExpressions(await fs.readFile(input));if(out)await fs.writeFile(out,JSON.stringify(r,null,2));console.log(JSON.stringify(r));}
