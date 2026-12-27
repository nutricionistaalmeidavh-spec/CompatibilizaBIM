import React from 'react';
import {casosDeConcreto,linhasDaSegundaConta} from '../../../../src/validation/concreteSecondOpinion.js';

/** A diferença para a calculadora, ao lado do resultado. Some da tela quando a calculadora não dimensiona concreto. */
export function SecondOpinion({calculator,output,onAnswer}:{calculator:string;output:any;onAnswer:(value:any)=>void}){
  const [answer,setAnswer]=React.useState<any>(null);
  const [error,setError]=React.useState('');
  const cases=React.useMemo(()=>{try{return casosDeConcreto(calculator,output);}catch(e:any){return [];}},[calculator,output]);
  React.useEffect(()=>{
    let current=true;setAnswer(null);setError('');
    if(!cases.length)return;
    const run=(globalThis as any).engineeringStorage?.math?.concrete;
    if(!run){setError('A segunda conta precisa do aplicativo instalado no computador.');return;}
    run(cases).then((a:any)=>{if(!current)return;if(!a.ok){setError(a.error);return;}setAnswer(a);onAnswer(a);}).catch((e:any)=>{if(current)setError(e.message||String(e));});
    return ()=>{current=false;};
  },[cases]);
  if(!cases.length)return null;
  const rows=answer?linhasDaSegundaConta(answer.answers):[],bad=rows.some((r:any)=>r.status==='differ');
  return <section className="cbim-second-opinion" aria-label="Segunda conta"><h3>Segunda conta, pelo Eurocode 2</h3>
    {!answer&&!error&&<p role="status">Refazendo a armadura por outro método…</p>}
    {error&&<p role="status">{error}</p>}
    {answer&&<><table className="cbim-setup-table"><thead><tr><th scope="col">O que foi comparado</th><th scope="col">Calculadora</th><th scope="col">Segunda conta</th><th scope="col">Diferença</th></tr></thead>
      <tbody>{rows.map((r:any)=><tr key={r.id} className={r.status}><th scope="row">{r.label}<br/><small>{r.texto}</small></th><td>{r.calculadora}</td><td>{r.segunda}</td><td><strong>{r.diferenca}</strong></td></tr>)}</tbody></table>
      {bad&&<p role="alert">As duas contas divergem. Entenda o motivo antes de usar o resultado.</p>}
      <details><summary>Como a segunda conta é feita</summary><ul>{Object.values(answer.sources).map((s:any)=><li key={s}>{s}</li>)}</ul></details></>}
  </section>;
}
