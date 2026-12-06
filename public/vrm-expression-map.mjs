// L/R are the avatar sides (front image right = L), matching the authoring kit.
export function vrmExpressionMapping(keys){
 const available=new Set(Object.keys(keys)),result=[];
 const add=(name,kind,components,eyes=false,mouth=false,blenderName=name)=>{if(Object.keys(components).every(k=>available.has(k)))result.push({name,kind,blenderName,keys:components,overrideBlink:eyes?'block':'none',overrideMouth:mouth?'block':'none',overrideLookAt:eyes?'block':'none'});};
 for(const k of ['aa','ih','ou','ee','oh'])add(k,'preset',{[k]:1});
 for(const [key,name,blender]of [['blink','blink','blink'],['blink_L','blinkLeft','blink_left'],['blink_R','blinkRight','blink_right']])add(name,'preset',{[key]:1},false,false,blender);
 for(const emotion of ['happy','angry','sad','relaxed','surprised'])add(emotion,'preset',{[emotion+'_eye']:1,[emotion+'_mouth']:1,['brow_'+emotion]:1},true,true);
 for(const k of available)if(!['aa','ih','ou','ee','oh','blink','blink_L','blink_R'].includes(k))add(k,'custom',{[k]:1},k.includes('eye')||k.startsWith('blink_smile'),k.includes('mouth'));
 return result;
}
