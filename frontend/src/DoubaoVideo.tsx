import {useEffect,useRef,useState} from 'react';
import {api} from './types';
import {ResultPreview} from './AutomaticVideo';

type Frame={id:string;url:string;timestamp:number};
type Video={status:string;progress:number;frames:Frame[];error?:string};
type Job={id:string;status:string;stage:string;progress:number;error?:string;references:string[];triptychUrl?:string;views?:string[];modelUrl?:string;draftId?:string;selection:{target:string}};
export default function DoubaoVideo(){
 const [id,setId]=useState<string|null>(()=>new URLSearchParams(location.search).get('doubaoVideo')||localStorage.getItem('doubaoVideoJob'));
 const [job,setJob]=useState<Job|null>(null),[videoId,setVideoId]=useState<string|null>(null),[video,setVideo]=useState<Video|null>(null);
 const [selected,setSelected]=useState<string[]>([]),[target,setTarget]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const [ready,setReady]=useState<{ready:boolean;hunyuanReady:boolean;message:string}|null>(null);
 const input=useRef<HTMLInputElement>(null),requestId=useRef<string|null>(null),pending=useRef(false);
 useEffect(()=>{let stopped=false;void api<typeof ready>('/video/doubao/status').then(r=>{if(!stopped)setReady(r)}).catch(e=>{if(!stopped)setError(String(e))});return()=>{stopped=true}},[]);
 useEffect(()=>{if(!videoId)return;let stopped=false;let timer:ReturnType<typeof setTimeout>;
  async function poll(){try{const r=await api<Video>('/video/jobs/'+videoId);if(stopped)return;setVideo(r);if(!['complete','failed'].includes(r.status))timer=setTimeout(poll,1500)}catch(e){if(!stopped)setError(String(e))}}
  void poll();return()=>{stopped=true;clearTimeout(timer)}
 },[videoId]);
 useEffect(()=>{if(!id)return;let stopped=false;let timer:ReturnType<typeof setTimeout>;
  async function poll(){try{const r=await api<Job>('/video/doubao/'+id);if(stopped)return;setJob(r);if(['queued','processing'].includes(r.status))timer=setTimeout(poll,2500)}catch(e){if(!stopped)setError(String(e))}}
  void poll();return()=>{stopped=true;clearTimeout(timer)}
 },[id]);
 const active=busy||!!id&&(!job||['queued','processing'].includes(job.status));
 async function upload(file:File){
  if(pending.current)return;pending.current=true;setBusy(true);setError('');
  try{if(file.size>100*1024*1024)throw new Error('视频不能超过 100MB');const form=new FormData();form.append('file',file);const r=await fetch('/api/video/analyze',{method:'POST',body:form});const data=await r.json();if(!r.ok)throw new Error(data.detail||'上传失败');setVideo(null);setSelected([]);requestId.current=null;setVideoId(data.jobId)}
  catch(e){setError(String(e))}finally{setBusy(false);pending.current=false}
 }
 async function generate(){
  if(pending.current)return;pending.current=true;setBusy(true);setError('');
  requestId.current??=crypto.randomUUID().replaceAll('-','');
  try{const result=await api<{jobId:string}>('/video/doubao',{videoId,frameIds:selected,target,requestId:requestId.current});localStorage.setItem('doubaoVideoJob',result.jobId);setJob(null);setId(result.jobId)}
  catch(e){setError(String(e))}finally{setBusy(false);pending.current=false}
 }
 return <section aria-label="豆包视频建模"><h3>选照片，生成家具模型</h3><p className="hint">上传视频 → 勾选同一件家具的 1–5 张照片 → 豆包三视图 → 混元 GLB。无需标注照片视角。</p>
 <button className="btn full" disabled={active||!!video&& !['complete','failed'].includes(video.status)} onClick={()=>input.current?.click()}>{busy?'处理中…':'上传视频并抽帧'}</button>
 <input ref={input} hidden type="file" accept="video/*,.mp4,.mov,.avi,.mkv" onChange={e=>{const f=e.target.files?.[0];if(f)void upload(f);e.target.value=''}}/>
 <p className="hint">最多 100MB、2 分钟。尽量选择清晰、不同角度且包含完整家具的画面。</p>
 {ready&&(!ready.ready||!ready.hunyuanReady)&&<p role="status">{!ready.ready?ready.message:'混元建模配置尚未就绪'}</p>}
 {video&&!['complete','failed'].includes(video.status)&&<p role="status">正在抽帧 {Math.round(video.progress*100)}%</p>}
 {video?.error&&<p role="alert">{video.error}</p>}
 {video?.status==='complete'&&<><h4>选择参考照片 · {selected.length}/5</h4><div style={{display:'grid',gridTemplateColumns:'repeat(2,minmax(0,1fr))',gap:8}}>
 {video.frames.map(f=><button key={f.id} aria-pressed={selected.includes(f.id)} aria-label={'选择 '+f.timestamp.toFixed(1)+' 秒照片'} disabled={active||selected.length>=5&&!selected.includes(f.id)} style={{padding:3,border:selected.includes(f.id)?'3px solid #437559':'1px solid #bbb',borderRadius:8}} onClick={()=>{setSelected(s=>s.includes(f.id)?s.filter(x=>x!==f.id):[...s,f.id]);requestId.current=null}}><img loading="lazy" src={f.url} alt={f.timestamp.toFixed(1)+' 秒'} style={{width:'100%',display:'block'}}/><span>{selected.includes(f.id)?'✓ ':''}{f.timestamp.toFixed(1)} 秒</span></button>)}</div>
 <label style={{display:'block',marginTop:12}}>要重建哪件家具？<input value={target} maxLength={200} disabled={active} placeholder="例如：画面中的棕色木椅" style={{width:'100%'}} onChange={e=>{setTarget(e.target.value);requestId.current=null}}/></label>
 <p className="hint">将所选照片发送给豆包，生成图再交给混元；使用对应账户额度。遮挡结构由 AI 推测，三视图和模型可能有偏差。</p>
 <button className="btn primary full" disabled={active||!selected.length||!target.trim()||!ready?.ready||!ready.hunyuanReady} onClick={()=>void generate()}>生成三视图并建模</button></>}
 {error&&<p role="alert">{error}</p>}
 {error&&id&&!job&&<button className="btn" onClick={()=>{setId(null);localStorage.removeItem('doubaoVideoJob');setError('')}}>清除失效任务记录</button>}
 {job&&<article><h4>{job.selection.target}</h4><p role="status">{job.stage}</p><progress max={1} value={job.progress} style={{width:'100%'}}/>
 <div style={{display:'flex',gap:4}}>{job.references.map(url=><img key={url} src={url} alt="所选参考照片" style={{width:'18%'}}/>)}</div>
 {job.triptychUrl&&<a href={job.triptychUrl} target="_blank" rel="noreferrer"><img src={job.triptychUrl} alt="豆包生成的正面、右侧面、背面三视图" style={{width:'100%'}}/></a>}
 {job.views&&<p className="hint">已按正面、右侧面、背面切分。已检查布局边界，家具结构和视角仍可能存在生成误差。</p>}
 {job.error&&<p role="alert">{job.error}</p>}
 {job.modelUrl&&<><ResultPreview url={job.modelUrl} label={job.selection.target}/><a className="btn" href={job.modelUrl} download>下载 GLB</a></>}
 {job.draftId&&<a className="btn" href={'/?furnitureDraft='+job.draftId}>查看家具草稿 / 确认尺寸</a>}
 </article>}<hr/></section>;
}
