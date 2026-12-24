'use strict';
const {randomUUID}=require('node:crypto');

function createJobQueue(worker){
  if(typeof worker!=='function')throw new TypeError('CBIM queue worker is required');
  const jobs=[];
  let draining=false;
  function finish(job,status,error){
    job.status=status;
    job.finishedAt=new Date().toISOString();
    if(error){job.error=error.message;job.reject(error);}
    delete job.input;
    delete job.resolve;
    delete job.reject;
    delete job.controller;
    while(jobs.length>100 && jobs[0].finishedAt)jobs.shift();
  }
  async function drain(){
    if(draining)return;
    draining=true;
    try{
      for(let job;(job=jobs.find(item=>item.status==='queued'));){
        job.status='running';
        job.startedAt=new Date().toISOString();
        const {signal}=job.controller;
        try{
          const result=await worker(job.input,signal);
          signal.throwIfAborted();
          job.resolve(result);
          finish(job,'completed');
        }catch(error){
          finish(job,signal.aborted?'cancelled':'failed',signal.reason||error);
        }
      }
    }finally{draining=false;}
  }
  function cancel(id){
    const job=jobs.find(item=>item.id===id);
    if(!job?.controller||job.controller.signal.aborted)return false;
    job.controller.abort(Error('Conversão cancelada.'));
    if(job.status==='queued')finish(job,'cancelled',job.controller.signal.reason);
    return true;
  }
  return {
    enqueue(input){
      const id=randomUUID();
      const promise=new Promise((resolve,reject)=>jobs.push({id,input,resolve,reject,
        controller:new AbortController(),label:String(input?.name||input?.input?.name||'Conversão CBIM'),
        status:'queued',createdAt:new Date().toISOString(),startedAt:null,finishedAt:null,error:null}));
      queueMicrotask(drain);
      return {id,promise};
    },
    cancel,
    cancelAll(){for(const job of [...jobs])cancel(job.id);},
    snapshot(){return jobs.map(({resolve,reject,controller,input,...job})=>job);}
  };
}
module.exports={createJobQueue};
