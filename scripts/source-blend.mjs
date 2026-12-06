import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {currentSourceBlend,registerSourceBlend,validateSourceBlend} from '../public/source-blend.mjs';
import {digest} from './project-write.mjs';
export async function captureLegacySource(p,files,folder){
 if(p.sourceBlend||!p.springSetup)return false;
 let bytes;try{bytes=await fs.readFile(path.join(folder,'work/character.blend'));}catch(e){if(e.code==='ENOENT')return false;throw e;}
 if(digest(bytes)!==p.springSetup.blendHash)throw Error('作業Blendに未登録の変更があります。制作元とモデルを一緒に登録してください。');
 await registerSourceBlend(p,files,bytes);return true;
}
export async function restoreSourceBlend(p,files,folder){
 validateSourceBlend(p);const r=currentSourceBlend(p);
 if(!r)throw Error(p.sourceBlend?'制作元Blendと現在のモデルが一致しません。モデルとBlendを一緒に登録してください。':'制作元Blendが同梱されていません。元の制作フォルダで保存し直すか、一致する制作元Blendを登録してください。');
 const bytes=files.get(r.path);if(!bytes||digest(bytes)!==r.sha256)throw Error('制作元Blendが欠落・破損しています。');
 // Immutable snapshots never overwrite an open or edited work/character.blend.
 const directory=path.join(folder,'work','sources');
 for(const d of [folder,path.join(folder,'work'),directory]){
  await fs.mkdir(d,{recursive:true});const s=await fs.lstat(d);if(s.isSymbolicLink()||!s.isDirectory())throw Error('制作元の復元先には通常のフォルダを指定してください。');
 }
 const target=path.join(directory,r.sha256+'.blend');
 try{const h=await fs.open(target,'wx');try{await h.writeFile(bytes);await h.sync();}finally{await h.close();}}
 catch(e){if(e.code!=='EEXIST')throw e;const stat=await fs.lstat(target);if(!stat.isFile()||stat.isSymbolicLink()||digest(await fs.readFile(target))!==r.sha256)throw Error('復元先のBlendに変更があります。上書きせず停止しました。');}
 return target;
}
export async function sourceForReview(p,files,folder){await captureLegacySource(p,files,folder);return restoreSourceBlend(p,files,folder);}

// Explicit migration for legacy archives; verifies both model and Blend identity.
if(process.argv[1]&&path.resolve(process.argv[1])===fileURLToPath(import.meta.url)){
 const {unpackProject,packProject}=await import('../public/project.mjs');
 const {writeProject}=await import('./project-write.mjs');
 const [projectFile,blendFile]=process.argv.slice(2);if(!projectFile||!blendFile)throw Error('Usage: node scripts/source-blend.mjs PROJECT.charakit MATCHING.blend');
 const original=await fs.readFile(projectFile),{project:p,files}=await unpackProject(original);await registerSourceBlend(p,files,await fs.readFile(blendFile));
 const packed=await packProject(p,files);await writeProject(projectFile,new Uint8Array(await packed.blob.arrayBuffer()),{input:projectFile,expected:digest(original)});
 console.log(JSON.stringify({sourceBlend:p.sourceBlend}));
}
