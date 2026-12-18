import {useEffect,useRef,useState} from 'react';
import type {FurnitureDraft,FurnitureJob} from './types';
import type {VideoFurnitureGroup} from './VideoFurnitureIntake';

type Result={stage:string;draftId?:string;error?:string;done?:boolean};
type Props={groups:VideoFurnitureGroup[];onClose:()=>void;onOpenDraft:(id:string)=>void};
async function request<T>(path:string,body?:FormData|object):Promise<T>{
 const response=await fetch(`/api${path}`,{method:body?'POST':'GET',body:body instanceof FormData?body:body?JSON.stringify(body):undefined,headers:body&&!(body instanceof FormData)?{'Content-Type':'application/json'}:undefined,signal:AbortSignal.timeout(30000)});
 const value=await response.json();if(!response.ok)throw new Error(typeof value.detail==='string'?value.detail:'请求失败，请到家具库检查草稿后重试');return value;
}
function Photo({file,label}:{file:File;label:string}){
 const [url,setUrl]=useState('');useEffect(()=>{const value=URL.createObjectURL(file);setUrl(value);return()=>URL.revokeObjectURL(value)},[file]);
 return <img src={url||undefined} alt={label} style={{width:100,height:80,objectFit:'contain'}}/>;
}
export default function VideoModelBatch({groups,onClose,onOpenDraft}:Props){
 const [results,setResults]=useState<Record<string,Result>>({}),[started,setStarted]=useState(false),[running,setRunning]=useState(false);
 const submitted=useRef(false),alive=useRef(true);
 useEffect(()=>{alive.current=true;return()=>{alive.current=false}},[]);
 useEffect(()=>{if(!running)return;const warn=(event:BeforeUnloadEvent)=>{event.preventDefault();event.returnValue=''};window.addEventListener('beforeunload',warn);return()=>window.removeEventListener('beforeunload',warn)},[running]);
 function update(id:string,patch:Partial<Result>){if(alive.current)setResults(previous=>({...previous,[id]:{...previous[id],...patch}}))}
 async function waitJob(path:string){
  const deadline=Date.now()+30*60*1000;
  while(alive.current&&Date.now()<deadline){const job=await request<FurnitureJob>(path);if(job.status==='complete'||job.status==='failed')return job;await new Promise(resolve=>setTimeout(resolve,1500))}
  throw new Error('状态跟踪已停止；已提交任务保留在家具库草稿中，请打开草稿查看。');
 }
 async function process(group:VideoFurnitureGroup){
  try{
   update(group.id,{stage:'上传选定图片'});
   const entries=Object.entries(group.files).filter((entry):entry is [string,File]=>!!entry[1]);
   const form=new FormData();entries.forEach(([,file])=>form.append('files',file));form.append('viewTypes',JSON.stringify(entries.map(([view])=>view)));
   const created=await request<{draftId:string;jobId:string|null}>('/furniture/analyze',form);
   update(group.id,{draftId:created.draftId,stage:'识别家具属性'});
   if(created.jobId)await waitJob(`/furniture/jobs/${created.jobId}`);
   if(!alive.current)return;
   const draft=await request<FurnitureDraft>(`/furniture/drafts/${created.draftId}`);
   await request(`/furniture/drafts/${draft.id}/save`,{expectedVersion:draft.version,properties:{...draft.properties,label:group.label}});
   if(!alive.current)return;
   update(group.id,{stage:'混元建模中'});
   const reconstruction=await request<{jobId:string}>(`/furniture/drafts/${draft.id}/reconstruct`,{});
   const job=await waitJob(`/furniture/reconstruction-jobs/${reconstruction.jobId}`);
   if(job.status==='failed')throw new Error(job.error||'混元建模失败，请打开草稿重试');
   update(group.id,{stage:'模型已生成 · 待确认入库',done:true});
  }catch(error){update(group.id,{stage:'需要处理',error:error instanceof Error?error.message:String(error)})}
 }
 async function start(){
  if(submitted.current)return;submitted.current=true;setStarted(true);setRunning(true);
  // Upload groups independently; the backend queues reconstruction tasks.
  await Promise.allSettled(groups.map(process));if(alive.current)setRunning(false);
 }
 return <div className="video-intake-backdrop"><section className="video-intake" role="dialog" aria-modal="true" aria-labelledby="batch-title">
  <div className="modal-heading"><h2 id="batch-title">混元批量建模 · {groups.length} 件家具</h2><button className="btn" disabled={running} onClick={onClose}>关闭</button></div>
  
  
  {groups.map(group=>{const result=results[group.id];return <article className="video-model-result" key={group.id}><h3>{group.label}</h3><div className="video-intake-frames">{Object.entries(group.files).map(([view,file])=>file&&<Photo key={view} file={file} label={`${group.label} ${view}`}/>)}</div><p role="status">{result?.stage||'等待提交'}</p>{result?.error&&<p role="alert">{result.error}</p>}{result?.draftId&&<button className="btn" disabled={running} onClick={()=>onOpenDraft(result.draftId!)}>{result.done?'核对模型并加入家具库':'打开草稿处理'}</button>}</article>})}
  
  {!started&&<button className="btn primary" onClick={()=>void start()}>开始混元建模（{groups.length} 件）</button>}
  {started&&!running&&<p>本批次处理结束。关闭后可在“自有家具库 → 草稿”逐件完成入库。</p>}
 </section></div>;
}
