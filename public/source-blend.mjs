import {safePath} from './archive.mjs';
const hash=s=>typeof s==='string'&&/^[a-f0-9]{64}$/.test(s);
export const sourceModelStamp=p=>JSON.stringify([p.updatedModel?.path,p.assets.find(a=>a.path===p.updatedModel?.path)?.sha256,p.placements,p.workflow?.attachHair]);
export function validateSourceBlend(p){
 const r=p.sourceBlend;if(r===undefined)return;
 safePath(r.path);
 if(r.version!==1||!hash(r.sha256)||r.path!==`documents/source-blend/${r.sha256}.blend`||typeof r.modelStamp!=='string'||r.modelStamp.length>32000||!p.documents?.some(d=>d.path===r.path&&d.sha256===r.sha256))throw Error('制作元Blendの参照・ハッシュ・モデル対応が不正です。');
}
export function currentSourceBlend(p){const r=p.sourceBlend;return r&&r.modelStamp===sourceModelStamp(p)&&r.sha256===p.springSetup?.blendHash&&p.springSetup.modelHash===p.assets.find(a=>a.path===p.updatedModel?.path)?.sha256?r:null;}
export async function registerSourceBlend(p,files,bytes){
 const data=new Uint8Array(bytes),sha256=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),b=>b.toString(16).padStart(2,'0')).join('');
 if(sha256!==p.springSetup?.blendHash||p.springSetup.modelHash!==p.assets.find(a=>a.path===p.updatedModel?.path)?.sha256)throw Error('制作元Blendが登録済みモデルと一致しません。');
 const path=`documents/source-blend/${sha256}.blend`;
 p.documents??=[];if(!p.documents.some(d=>d.path===path))p.documents.push({path,sha256,filename:'character.blend'});
 files.set(path,data);p.sourceBlend={version:1,path,sha256,modelStamp:sourceModelStamp(p)};return p.sourceBlend;
}
