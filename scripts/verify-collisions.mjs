import './verify-springs.mjs'; // Registers the bundled three resolver in Node.
import fs from 'node:fs/promises';
import {createHash} from 'node:crypto';
const [vrm,configFile,output]=process.argv.slice(2);
if(!vrm||!configFile||!output)throw Error('Usage: node scripts/verify-collisions.mjs MODEL.vrm CONFIG.json REPORT.json');
const config=JSON.parse(await fs.readFile(configFile,'utf8')),bytes=await fs.readFile(vrm);
const {verifyCollisionMotion}=await import('../public/collision-physics.mjs');
const report=await verifyCollisionMotion(bytes,{...config,walk:config.walk?await fs.readFile(config.walk):undefined});
report.sha256=createHash('sha256').update(bytes).digest('hex');
await fs.writeFile(output,JSON.stringify(report,null,2),{flag:'wx'});
console.log(JSON.stringify(report));
