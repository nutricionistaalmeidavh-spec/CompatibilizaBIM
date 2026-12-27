import {conferirPortico} from '../../../../src/analysis/frameCheck.js';
self.onmessage=({data}:MessageEvent<any>)=>{
  self.postMessage(data.combinations.map((c:any)=>{try{return conferirPortico(data.linear,c.name,c.displacements);}catch(e:any){return {nome:c.name,erro:e.message||String(e)};}}));
};
