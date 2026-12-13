import fs from 'node:fs';
import path from 'node:path';
import {emptyBuilding, validateBuilding} from '../src/building.js';
import {validatePlan} from '../src/floor-plan.js';

const MAX_BYTES = 8 * 1024 ** 2;

/**
 * Development-only middleware for the building, in <root>/data:
 *   GET, PUT /__building            building.json: the door links
 *   GET /__building/rooms           floor-plan.json: {room id: plan}, the rooms' floors and the way their doors face
 *   PUT /__building/rooms/<id>      one of them
 */
export function buildingStore(root) {
  const links=path.join(root,'data/building.json'),plans=path.join(root,'data/floor-plan.json');
  function write(target,text) {
    const temporary=target+'.tmp';
    fs.mkdirSync(path.dirname(target),{recursive:true});
    fs.writeFileSync(temporary,text+'\n');
    fs.renameSync(temporary,target);
  }
  const readPlans=()=>{
    if(!fs.existsSync(plans))return {};
    const saved=JSON.parse(fs.readFileSync(plans,'utf8'));
    if(!saved||typeof saved!=='object'||Array.isArray(saved))throw Error('not a list of rooms.');
    return saved;
  };
  /** Read a JSON body, check it and save it. */
  function save(req,res,check,store) {
    const chunks=[];let size=0;
    req.on('data',chunk=>{size+=chunk.length;if(size>MAX_BYTES){res.statusCode=413;res.end('Building file is too large.');req.destroy();}else chunks.push(chunk);});
    req.on('end',()=>{
      if(res.writableEnded)return;
      let checked;
      try{checked=check(JSON.parse(Buffer.concat(chunks).toString('utf8')));}
      catch(error){res.statusCode=400;return res.end(error.message);}
      try{store(checked);res.statusCode=204;res.end();}
      catch(error){res.statusCode=500;res.end(error.message);}
    });
  }
  return (req,res,next)=>{
    const pathname=new URL(req.url,'http://localhost').pathname;
    const room=pathname.match(/^\/__building\/rooms\/([a-zA-Z0-9-]{1,100})$/)?.[1];
    if(pathname!=='/__building'&&pathname!=='/__building/rooms'&&!room)return next();
    res.setHeader('Cache-Control','no-store');
    if(req.method==='PUT'&&pathname!=='/__building/rooms'){
      // Same-origin pages only, as for places (scene-library.mjs).
      const origin=req.headers.origin;
      if(origin&&(!URL.canParse(origin)||new URL(origin).host!==req.headers.host)){res.statusCode=403;return res.end('Cross-origin save refused.');}
      if(!room)return save(req,res,validateBuilding,building=>write(links,JSON.stringify(building,null,2)));
      return save(req,res,validatePlan,plan=>{
        let saved={};try{saved=readPlans();}catch{/* Measured data: a damaged file is simply replaced. */}
        // Rooms that have left the library go with it.
        const library=path.join(root,'data/scene-library');
        saved=Object.fromEntries(Object.entries(saved).filter(([id])=>fs.existsSync(path.join(library,id))));
        write(plans,JSON.stringify({...saved,[room]:plan}));
      });
    }
    if(req.method!=='GET'||room){res.statusCode=405;return res.end();}
    try{
      // A damaged links file is an error, not an empty building: the next save would overwrite its links.
      const answer=pathname==='/__building'?(fs.existsSync(links)?validateBuilding(JSON.parse(fs.readFileSync(links,'utf8'))):emptyBuilding()):readPlans();
      res.setHeader('Content-Type','application/json');res.end(JSON.stringify(answer));
    }catch(error){res.statusCode=500;res.end((pathname==='/__building'?'data/building.json':'data/floor-plan.json')+' cannot be read: '+error.message);}
  };
}
