import {useEffect,useMemo,useRef,useState} from 'react';
import {api,type Item as FurnitureItem} from './types';
import FurniturePreview from './FurniturePreview';
export function ResultPreview({url,label}:{url:string;label:string}){const item=useMemo<FurnitureItem>(()=>({id:url,label,category:'chair',width:1,depth:1,height:1,x:0,z:0,rotation:0,locked:false,keep:true,source:'brought',assetUrl:url,preserveModelAspect:true}),[url,label]);return <><FurniturePreview item={item}/><p className="hint">预览保持模型原始比例，整体缩放显示，不代表实物尺寸。</p></>}

type Item={label:string;status:string;sourceUrl?:string;views?:string[];modelUrl?:string;draftId?:string;error?:string};
type Job={id:string;status:string;stage:string;progress:number;items:Item[];error?:string;notice?:string};
export default function AutomaticVideo(){
 const [id,setId]=useState(()=>{const shared=new URLSearchParams(window.location.search).get('automaticVideo');return shared&&/^[a-f0-9]{32}$/.test(shared)?shared:localStorage.getItem('automaticVideoJob')});
 const [job,setJob]=useState<Job|null>(null),[error,setError]=useState(''),[uploading,setUploading]=useState(false);
 const [ready,setReady]=useState<{ready:boolean;message:string;setup?:{status:string;message:string}}|null>(null);
 const input=useRef<HTMLInputElement>(null);
 useEffect(()=>{let stopped=false;let timer:ReturnType<typeof setTimeout>;async function check(){try{const result=await api<{ready:boolean;message:string;setup?:{status:string;message:string}}>('/video/automatic/status');if(stopped)return;setReady(result);if(!result.ready)timer=setTimeout(check,10000)}catch(e){if(!stopped){setError(String(e));timer=setTimeout(check,10000)}}}void check();return()=>{stopped=true;clearTimeout(timer)}},[]);
 useEffect(()=>{
  if(!id)return;
  let stopped=false;let timer:ReturnType<typeof setTimeout>;
  async function poll(){try{const result=await api<Job>(`/video/automatic/${id}`);if(stopped)return;setJob(result);setError('');if(['queued','processing'].includes(result.status))timer=setTimeout(poll,2500)}catch(e){if(!stopped){setError(String(e));timer=setTimeout(poll,5000)}}}
  void poll();return()=>{stopped=true;clearTimeout(timer)};
 },[id]);
 const active=uploading||!!id&&(!job||['queued','processing'].includes(job.status));
 async function upload(file:File){
  setUploading(true);setError('');
  try{const form=new FormData();form.append('file',file);const response=await fetch('/api/video/automatic',{method:'POST',body:form});const result=await response.json();if(!response.ok)throw new Error(result.detail||'上传失败');localStorage.setItem('automaticVideoJob',result.jobId);setJob(null);setId(result.jobId)}catch(e){setError(String(e))}finally{setUploading(false)}
 }
 return <section aria-label="全自动视频建模"><h3>全自动建模 · CPU 实验</h3><p className="hint">上传视频 → 自动抽帧与分割 → Zero123++ 六视图 → 混元模型。无需选图或标注视角，每次最多三件物品。</p><p className="hint">CPU 推理可能耗时较长；生成的遮挡面属于 AI 推测。混元使用自动匹配的近似前后视图。</p><button className="btn primary full" disabled={active||!ready?.ready} onClick={()=>input.current?.click()}>{uploading?'上传中…':active?'自动建模进行中…':'上传视频并自动建模'}</button><input ref={input} hidden type="file" accept="video/*,.mp4,.mov,.avi,.mkv" onChange={e=>{const file=e.target.files?.[0];if(file)void upload(file);e.target.value=''}}/>{ready&&!ready.ready&&<p role="status">{ready.message}{ready.setup?.message&&<><br/>{ready.setup.message}</>}</p>}{error&&<p role="alert">{error}</p>}{error&&id&&!job&&<button className="btn" onClick={()=>{localStorage.removeItem("automaticVideoJob");setId(null);setError("")}}>清除失效任务记录</button>}{job&&<><p role="status">{job.stage}</p><progress max={1} value={job.progress} style={{width:'100%'}}/>{job.error&&<p role="alert">{job.error}</p>}{job.notice&&<p className="hint">{job.notice}</p>}{job.items.map((item,i)=><article key={i}><h4>{item.label} · {item.status==='complete'?'模型已生成':item.status==='failed'?'失败':item.status==='processing'?'处理中':'排队中'}</h4>{item.sourceUrl&&<img src={item.sourceUrl} alt="自动选定并分割的物品" style={{width:120}}/>}{item.views&&<div style={{display:'grid',gridTemplateColumns:'repeat(3,1fr)',gap:4}}>{item.views.map((url,k)=><img key={url} src={url} alt={`AI 生成视图 ${k+1}`} style={{width:'100%'}}/>)}</div>}{item.error&&<p role="alert">{item.error}</p>}{item.modelUrl&&<><ResultPreview url={item.modelUrl} label={item.label}/><a className="btn" href={item.modelUrl} download>下载 GLB</a><a className="btn" href={`/?furnitureDraft=${item.draftId}`}>查看模型 / 加入家具库</a></>}</article>)}</>}<hr/></section>;
}
