import {useEffect,useRef,useState} from 'react';
import type {VideoJob} from './types';
import './video-intake.css';
import MaskCorrection from './MaskCorrection';

const views=[['front','主图'],['left_front','左前45°'],['right_front','右前45°'],['left','左侧'],['right','右侧'],['back','背面'],['top','顶部'],['bottom','底部']] as const;
export type VideoFurnitureGroup={id:string;label:string;files:Partial<Record<string,File>>};
export type VideoSelection={url:string;bbox?:number[];objectId?:string;segmentUrl?:string};
type SegmentedObject={id:string;label:string;confidence:number;image:string;cleanImage?:string;cleanError?:string;mask?:string;cleanMask?:string;warnings?:string[];occupancy?:number;cleanOccupancy?:number;bbox:number[];inferred?:boolean;completionId?:string};
type Props={video:VideoJob;initial:VideoSelection;onClose:()=>void;onContinue:(groups:VideoFurnitureGroup[])=>void};
function overlap(a:number[],b:number[]){const intersection=Math.max(0,Math.min(a[2],b[2])-Math.max(a[0],b[0]))*Math.max(0,Math.min(a[3],b[3])-Math.max(a[1],b[1]));return intersection/Math.max(.00001,(a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-intersection)}
function asFile(image:string,view:string){const bytes=Uint8Array.from(atob(image.split(',')[1]),char=>char.charCodeAt(0));return new File([bytes],`video-furniture-${view}.jpg`,{type:'image/jpeg'})}
export default function VideoFurnitureIntake({video,initial,onClose,onContinue}:Props){
 const [url,setUrl]=useState(initial.url),[view,setView]=useState('front'),[objects,setObjects]=useState<SegmentedObject[]>([]),[selected,setSelected]=useState<string|null>(null);
 const [groups,setGroups]=useState([{id:'first',label:'家具 1',images:{} as Record<string,SegmentedObject>}]),[active,setActive]=useState('first');
 const current=groups.find(group=>group.id===active)!;
 const saved=current.images;
 function setSaved(update:(previous:Record<string,SegmentedObject>)=>Record<string,SegmentedObject>){setGroups(previous=>previous.map(group=>group.id===active?{...group,images:update(group.images)}:group))}
 const [busy,setBusy]=useState(true),[error,setError]=useState(''),[confirmed,setConfirmed]=useState(false),[retry,setRetry]=useState(0);
 const completing=false;
 const [correction,setCorrection]=useState<{image:string;mask:string;warnings:string[]}|null>(null),[qualityAccepted,setQualityAccepted]=useState(false);
 const [cleanBackground,setCleanBackground]=useState(true);
 const cache=useRef(new Map<string,SegmentedObject[]>());
 useEffect(()=>{
  const controller=new AbortController();let cancelled=false;
  setBusy(true);setError('');setObjects([]);setSelected(null);
  async function run(){
   try{
    const segmentUrl=video.frames.find(frame=>frame.url===url)?.segmentUrl||(url===initial.url?initial.segmentUrl:undefined);
    const objectId=url===initial.url?initial.objectId:undefined;
    const cacheKey=`${url}:${objectId??''}`;
    let results=cache.current.get(cacheKey);
    if(!results){
     let response:Response;
     if(segmentUrl){
      response=await fetch(segmentUrl+(objectId!==undefined?`?objectId=${encodeURIComponent(objectId)}`:''),{signal:controller.signal});
     }else{
     const frame=await fetch(url,{signal:controller.signal});if(!frame.ok)throw new Error('视频画面已失效，请重新分析视频。');
     const form=new FormData();form.append('file',await frame.blob(),'frame.jpg');
     response=await fetch('/api/furniture/segment',{method:'POST',body:form,signal:controller.signal});
     }
     const body=await response.json();if(!response.ok)throw new Error(typeof body.detail==='string'?body.detail:'自动分割失败，请换一帧重试。');
     results=body.objects as SegmentedObject[];if(cancelled)return;cache.current.set(cacheKey,results);
    }
    if(cancelled)return;setObjects(results);
    if(!results.length){setError('没有找到可分割的家具，请换一张家具更完整、遮挡更少的画面。');return}
    if(objectId!==undefined){
     if(results.some(object=>object.id===objectId))setSelected(objectId);
     else setError('未找到原候选目标，请重新分析视频。');
    }
    else if(url===initial.url&&initial.bbox){const ranked=[...results].sort((a,b)=>overlap(b.bbox,initial.bbox!)-overlap(a.bbox,initial.bbox!));if(overlap(ranked[0].bbox,initial.bbox)>.2)setSelected(ranked[0].id)}
    else if(results.length===1)setSelected(results[0].id);
   }catch(error){if(!cancelled)setError(error instanceof Error?error.message:String(error))}
   finally{if(!cancelled)setBusy(false)}
  }
  run();return()=>{cancelled=true;controller.abort()};
 },[url,initial.url,initial.bbox,initial.objectId,initial.segmentUrl,video.frames,retry]);
 useEffect(()=>{const close=(event:KeyboardEvent)=>{if(event.key==='Escape')onClose()};document.addEventListener('keydown',close);return()=>document.removeEventListener('keydown',close)},[onClose]);
 const target=objects.find(object=>object.id===selected);
 useEffect(()=>{setQualityAccepted(false)},[active,view]);
 useEffect(()=>{setCorrection(null);setQualityAccepted(false)},[url,selected]);
 const prepared=target&&cleanBackground&&target.cleanImage?{...target,image:target.cleanImage,occupancy:target.cleanOccupancy}:target;
 const corrected=prepared&&correction?{...prepared,image:correction.image}:prepared;
 const chosen=corrected;
 const warnings=[...(target?.warnings||[]),...(correction?.warnings||[])];
 const previous=Object.entries(saved).find(([slot])=>slot!==view)?.[1];
 if(corrected?.occupancy&&previous?.occupancy&&corrected.occupancy<previous.occupancy*.6)warnings.push('此帧前景占比比同组已选图低很多，可能是视角变化或部件丢失，请对照检查。');
 if(target&&previous&&previous.confidence-target.confidence>.25)warnings.push('同组家具在此帧的识别置信度明显降低，请对照已选画面检查遮挡、缺腿或误选。');
 return <div className="video-intake-backdrop"><section className="video-intake" role="dialog" aria-modal="true" aria-labelledby="video-intake-title">
  <div className="modal-heading"><h2 id="video-intake-title">为多件家具选择建模图片</h2><button className="btn" disabled={completing} onClick={onClose}>取消</button></div>
  <div className="video-crop-actions" aria-label="家具分组">{groups.map(group=><button className="btn" key={group.id} aria-pressed={active===group.id} disabled={completing} onClick={()=>{setActive(group.id);setView('front')}}>{group.label} · {Object.keys(group.images).length} 张</button>)}<button className="btn" disabled={completing} onClick={()=>{const id=crypto.randomUUID();setGroups(previous=>[...previous,{id,label:`家具 ${previous.length+1}`,images:{}}]);setActive(id);setView('front');setConfirmed(false)}}>添加另一件家具</button></div>
  <div className="video-crop-actions"><label>家具名称 <input aria-label="家具名称" maxLength={100} value={current.label} onChange={event=>{const label=event.target.value;setGroups(previous=>previous.map(group=>group.id===active?{...group,label}:group));setConfirmed(false)}}/></label><button className="text-btn" disabled={groups.length===1||completing} onClick={()=>{setGroups(previous=>previous.filter(group=>group.id!==active));setActive(groups.find(group=>group.id!==active)!.id);setConfirmed(false)}}>移除此家具</button></div>
  <div className="video-seg-comparison"><img src={url} alt="原始视频画面"/>{target?<img src={corrected?.image} alt="自动分割结果"/>:<div role="status">{busy?'正在本机自动分割家具…':'请选择分割出的家具'}</div>}</div>
  <label className="video-intake-confirm"><input type="checkbox" checked={cleanBackground} disabled={completing||!target?.cleanImage} onChange={event=>{setCleanBackground(event.target.checked);setCorrection(null);setQualityAccepted(false)}}/>清理背景</label>
  {target&&(target.mask||target.cleanMask)&&<MaskCorrection key={`${url}-${target.id}-${cleanBackground}`} url={url} mask={correction?.mask||(cleanBackground?target.cleanMask||target.mask:target.mask)||''} onApply={value=>{setCorrection(value);setQualityAccepted(false);}}/>}
  {correction&&<button className="text-btn" onClick={()=>{setCorrection(null);setQualityAccepted(false)}}>撤销全部纠错</button>}
  {!!warnings.length&&<div role="status"><ul>{Array.from(new Set(warnings)).map(warning=><li key={warning}>{warning}</li>)}</ul><label><input type="checkbox" checked={qualityAccepted} onChange={event=>setQualityAccepted(event.target.checked)}/>我已对照原图检查完整性，仍使用此图</label></div>}
  {target?.cleanError&&<p role="status">{target.cleanError}</p>}
  {error&&<p role="alert" className="error-message">{error}</p>}
  {!busy&&!completing&&<button className="text-btn" onClick={()=>{cache.current.clear();setRetry(value=>value+1)}}>重新加载此画面</button>}
  <div className="video-intake-frames" aria-label="机器分割出的家具">{objects.map(object=><button key={object.id} className={selected===object.id?'selected':''} aria-pressed={selected===object.id} disabled={completing} onClick={()=>setSelected(object.id)}><img src={object.image} alt={`分割出的${object.label}`}/><span>{object.label} · {Math.round(object.confidence*100)}%</span></button>)}</div>
  <div className="video-crop-actions"><label>图片视角 <select aria-label="图片视角" value={view} disabled={completing} onChange={event=>setView(event.target.value)}>{views.map(([id,label])=><option key={id} value={id}>{label}</option>)}</select></label><button className="btn primary" disabled={!chosen||busy||completing||!!warnings.length&&!qualityAccepted} onClick={()=>{if(chosen){setSaved(previous=>({...previous,[view]:chosen}));setConfirmed(false)}}}>{saved[view]?'替换此视角':'保存此视角'}</button></div>
  <div className="video-intake-frames" aria-label="选择关键帧">{video.frames.map(frame=><button className={url===frame.url?'selected':''} aria-pressed={url===frame.url} key={frame.id} disabled={completing} onClick={()=>setUrl(frame.url)}><img src={frame.url} alt={`${frame.timestamp.toFixed(1)}秒画面`}/><span>{frame.timestamp.toFixed(1)} s</span></button>)}</div>
  <h3>已选视角 · {Object.keys(saved).length}/8</h3>
  <div className="video-intake-frames">{views.map(([id,label])=>saved[id]&&<div key={id}><img src={saved[id].image} alt="已选分割图片"/><span>{label}{saved[id].inferred?' · AI推测补全':''}</span><button className="text-btn" aria-label={`移除${label}`} onClick={()=>{setSaved(previous=>{const next={...previous};delete next[id];return next});setConfirmed(false)}}>移除</button></div>)}</div>
  <label className="video-intake-confirm"><input type="checkbox" checked={confirmed} onChange={event=>setConfirmed(event.target.checked)}/>每组图片属于同一件家具，各组主图、分割结果和视角正确。</label>
  <button className="btn primary" disabled={groups.some(group=>!group.images.front||!group.label.trim())||!confirmed||completing} onClick={()=>onContinue(groups.map(group=>({id:group.id,label:group.label.trim(),files:Object.fromEntries(views.filter(([view])=>group.images[view]).map(([view])=>[view,asFile(group.images[view].image,group.images[view].inferred?`ai-completed-${view}`:view)]))})))}>继续到家具建模</button>
 </section></div>;
}
