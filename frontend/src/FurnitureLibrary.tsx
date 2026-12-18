import {useEffect,useMemo,useRef,useState} from 'react';
import {api,clone,type CatalogItem,type FurnitureAsset,type FurnitureDraft,type FurnitureJob,type FurnitureParameters,type FurnitureProperties,type Item} from './types';
import {parameterKeys,resetCategoryParameters} from './furnitureMesh';
import {completeFurnitureProperties} from './furnitureProperties';
import FurniturePreview from './FurniturePreview';
import WorkspaceModal from './WorkspaceModal';

type Props={catalog:CatalogItem[];onClose:()=>void;onAdd:(asset:FurnitureAsset)=>void;initialDraftId?:string|null;initialFiles?:Partial<Record<string,File>>};
const publishConfirmations={category:true,label:true,dimensions:true,direction:true,structure:true};
const parameterNames:Record<keyof FurnitureParameters,string>={primaryColor:'主色',secondaryColor:'辅助色',material:'外观材质',hasBack:'靠背',hasArms:'扶手',hasLegs:'支腿',drawerCount:'抽屉数量',doorCount:'柜门数量',shelfCount:'层板数量',seatCount:'座位数',seatHeightRatio:'座面高度 / 总高'};
const materialNames={unknown:'未知',wood:'木质外观',fabric:'织物外观',leather:'皮革外观',metal:'金属外观',plastic:'塑料外观',glass:'玻璃外观',mixed:'混合'};
const angleSlots=[['front','主图'],['left_front','左前45°'],['right_front','右前45°'],['left','左侧'],['right','右侧'],['back','背面'],['top','顶部'],['bottom','底部']] as const;

export function furnitureInstance(asset:FurnitureAsset,x:number,z:number):Item{
 const snapshot=clone(asset.snapshot);
 return {id:crypto.randomUUID(),label:snapshot.label,category:snapshot.category,width:snapshot.width,depth:snapshot.depth,height:snapshot.height,x,z,rotation:0,keep:false,locked:false,source:'brought',assetUrl:asset.assetUrl,photoUrl:asset.photoUrls[0],furnitureAssetId:asset.id,furnitureSnapshot:snapshot};
}

function LibraryModelPreview({asset}:{asset:FurnitureAsset}){
 const host=useRef<HTMLDivElement>(null),[visible,setVisible]=useState(false);
 const item=useMemo(()=>furnitureInstance(asset,0,0),[asset]);
 useEffect(()=>{
  const element=host.current;if(!element)return;
  const observer=new IntersectionObserver(entries=>setVisible(entries[0]?.isIntersecting||false));
  observer.observe(element);return()=>observer.disconnect();
 },[]);
 return <div className="furniture-card-preview" ref={host} style={{height:160,minWidth:0}}>
  {visible?<FurniturePreview item={item}/>:<p style={{padding:16}}>滚动查看三维模型</p>}
 </div>;
}

async function multipart<T>(path:string,form:FormData):Promise<T>{
 const response=await fetch(`/api${path}`,{method:'POST',body:form});
 const body=await response.json();if(!response.ok)throw new Error(typeof body.detail==='string'?body.detail:'提交失败');return body;
}

function AngleSlot({view,label,file,onSelect,onRemove}:{view:string;label:string;file?:File;onSelect:(file:File|undefined)=>void;onRemove:()=>void}){
 const [url,setUrl]=useState('');
 useEffect(()=>{if(!file){setUrl('');return}const source=URL.createObjectURL(file);setUrl(source);return()=>URL.revokeObjectURL(source)},[file]);
 return <div className={`furniture-angle-card angle-${view}`}>
  <label className="furniture-angle-select">{url?<img src={url} alt={`${label}预览`}/>:<span className="furniture-angle-placeholder">＋</span>}<span>{label}{view==='front'?'（必选）':''}</span><input type="file" aria-label={`上传${label}`} accept=".jpg,.jpeg,.png,.webp" onChange={event=>{onSelect(event.target.files?.[0]);event.target.value=''}}/></label>
  {file&&<button type="button" className="furniture-angle-remove" onClick={onRemove}>移除</button>}
 </div>
}

export default function FurnitureLibrary({catalog,onClose,onAdd,initialDraftId,initialFiles}:Props){
 const [assets,setAssets]=useState<FurnitureAsset[]>([]),[drafts,setDrafts]=useState<FurnitureDraft[]>([]),[draft,setDraft]=useState<FurnitureDraft|null>(null),[properties,setProperties]=useState<FurnitureProperties|null>(null);
 const [slotFiles,setSlotFiles]=useState<Partial<Record<string,File>>>(initialFiles||{}),[uploadMode,setUploadMode]=useState<'single'|'multi'>(Object.keys(initialFiles||{}).length>1?'multi':'single'),[busy,setBusy]=useState(false),[message,setMessage]=useState(''),[jobId,setJobId]=useState<string|null>(null),[job,setJob]=useState<FurnitureJob|null>(null);
 const [modelLoaded,setModelLoaded]=useState(false);
 const [reconstructionJobId,setReconstructionJobId]=useState<string|null>(null),[reconstructionJob,setReconstructionJob]=useState<FurnitureJob|null>(null);
 const [status,setStatus]=useState<{enabled:boolean;message:string;reconstruction:{enabled:boolean;message:string}}|null>(null),[dirty,setDirty]=useState(false),[styleText,setStyleText]=useState('');
 const editorRef=useRef<HTMLFieldSetElement>(null);
 const requestId=useRef(crypto.randomUUID()),pendingPublish=useRef<{draftId:string;expectedVersion:number;assetUrl:string;requestId:string}|null>(null),openGeneration=useRef(0),alive=useRef(true),inFlight=useRef(false);
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;openGeneration.current++}},[]);
 async function refresh(){const listing=await api<{assets:FurnitureAsset[];drafts:FurnitureDraft[]}>('/furniture');if(alive.current){setAssets(listing.assets);setDrafts(listing.drafts)}}
 useEffect(()=>{refresh().catch(error=>setMessage(String(error)));api<{enabled:boolean;message:string;reconstruction:{enabled:boolean;message:string}}>('/furniture/status').then(setStatus).catch(error=>setMessage(String(error)))},[]);
 useEffect(()=>{if(initialDraftId)openDraft(initialDraftId)},[initialDraftId]);
 useEffect(()=>{
  if(!draft)return;
  const frame=requestAnimationFrame(()=>editorRef.current?.scrollIntoView({block:'start',behavior:'smooth'}));
  return()=>cancelAnimationFrame(frame);
 },[draft?.id]);
 function loadDraft(value:FurnitureDraft){const completed=completeFurnitureProperties(value.properties,catalog);setDraft(value);setProperties(completed);setStyleText(completed.styleTags.join(','));setDirty(false);setModelLoaded(false);requestId.current=crypto.randomUUID();pendingPublish.current=null;setReconstructionJobId(value.reconstructionJobId||null)}
 function clearEditor(){setDraft(null);setProperties(null);setJob(null);setJobId(null);setReconstructionJobId(null);setReconstructionJob(null);setDirty(false);setStyleText('');pendingPublish.current=null;requestId.current=crypto.randomUUID()}
 async function openDraft(identifier:string){
  if(inFlight.current)return;const generation=++openGeneration.current;setJobId(null);setReconstructionJobId(null);
  try{
   const value=await api<FurnitureDraft>(`/furniture/drafts/${identifier}`);
   const [previousJob,previousReconstruction]=await Promise.all([
    value.jobId?api<FurnitureJob>(`/furniture/jobs/${value.jobId}`):Promise.resolve(null),
    value.reconstructionJobId?api<FurnitureJob>(`/furniture/reconstruction-jobs/${value.reconstructionJobId}`):Promise.resolve(null),
   ]);
   if(!alive.current||generation!==openGeneration.current)return;
   // Read historical job state before enabling edits. Re-polling a completed
   // job would reload the stored draft and overwrite a user's unsaved input.
   loadDraft(value);setJob(previousJob);setReconstructionJob(previousReconstruction);
   const running=(task:FurnitureJob|null)=>task&&['queued','processing'].includes(task.status);
   setJobId(running(previousJob)?value.jobId:null);
   setReconstructionJobId(running(previousReconstruction)?value.reconstructionJobId||null:null);
   setMessage(previousJob?.error||previousReconstruction?.error||'');
  }catch(error){if(alive.current&&generation===openGeneration.current)setMessage(String(error))}
 }
 useEffect(()=>{
  if(!jobId)return;let cancelled=false,timer:ReturnType<typeof setTimeout>;const generation=openGeneration.current;
  const stale=()=>cancelled||!alive.current||generation!==openGeneration.current;
  const poll=async()=>{
   try{const result=await api<FurnitureJob>(`/furniture/jobs/${jobId}`);if(stale())return;setJob(result);
    if(result.errorCode==='draft_deleted'){clearEditor();setMessage('');refresh().catch(()=>{});return}
    if(result.status==='complete'||result.status==='failed'){
     const value=await api<FurnitureDraft>(`/furniture/drafts/${result.draftId}`);if(stale())return;loadDraft(value);setJobId(null);if(result.error)setMessage(result.error);if(!value.modelUrl&&!value.reconstructionJobId){const reconstruction=await api<{jobId:string}>(`/furniture/drafts/${value.id}/reconstruct`,{});setReconstructionJobId(reconstruction.jobId)}refresh().catch(()=>{});
    }else timer=setTimeout(poll,1200);
   }catch(error){if(!stale()){setMessage(`状态查询失败，草稿已保留。`);timer=setTimeout(poll,3000)}}
  };poll();return()=>{cancelled=true;clearTimeout(timer)};
 },[jobId]);
 useEffect(()=>{
  if(!reconstructionJobId)return;let cancelled=false,timer:ReturnType<typeof setTimeout>;const generation=openGeneration.current;
  const poll=async()=>{
   try{const result=await api<FurnitureJob>(`/furniture/reconstruction-jobs/${reconstructionJobId}`);if(cancelled||generation!==openGeneration.current)return;setReconstructionJob(result);
    if(result.status==='complete'||result.status==='failed'){
     const value=await api<FurnitureDraft>(`/furniture/drafts/${result.draftId}`);if(cancelled||generation!==openGeneration.current)return;
     loadDraft(value);setReconstructionJobId(null);if(result.error)setMessage(result.error);return;
    }
   }catch(error){if(!cancelled)setMessage(String(error))}
   timer=setTimeout(poll,3000);
  };poll();return()=>{cancelled=true;clearTimeout(timer)};
 },[reconstructionJobId]);
 function update(patch:Partial<FurnitureProperties>){
  if(!properties)return;let next={...properties,...patch,dimensionSources:{...properties.dimensionSources}};
  for(const key of ['width','depth','height'] as const){
   if(key in patch)next.dimensionSources[key]=draft&&patch[key]===draft.properties[key]?draft.properties.dimensionSources[key]:patch[key]===null?'unknown':'user';
   if('category' in patch&&patch.category!==properties.category&&next.dimensionSources[key]==='template'){next[key]=null;next.dimensionSources[key]='unknown'}
  }
  if('category' in patch)next=completeFurnitureProperties(next,catalog);
  setProperties(next);setDirty(true);pendingPublish.current=null;requestId.current=crypto.randomUUID();
 }
 function updateParameter(key:keyof FurnitureParameters,value:unknown){if(properties)update({parameters:{...properties.parameters,[key]:value}})}
 async function guarded(operation:()=>Promise<void>){if(inFlight.current)return;inFlight.current=true;setBusy(true);setMessage('');try{await operation()}catch(error){if(alive.current)setMessage(error instanceof Error?error.message:String(error))}finally{inFlight.current=false;if(alive.current)setBusy(false)}}
 async function submit(){await guarded(async()=>{
  const slots=uploadMode==='single'?angleSlots.slice(0,1):angleSlots;
  const files=slots.map(([view])=>slotFiles[view]).filter((file):file is File=>!!file);
  const views=slots.map(([view])=>view).filter(view=>!!slotFiles[view]);
  if(!slotFiles.front)throw new Error('请先上传主图');
  if(!files.length||files.length>8)throw new Error('请选择1—8张图片');
  const form=new FormData();files.forEach(file=>form.append('files',file));form.append('viewTypes',JSON.stringify(views));
  const result=await multipart<{draftId:string;jobId:string|null}>('/furniture/analyze',form);openGeneration.current++;
  const value=await api<FurnitureDraft>(`/furniture/drafts/${result.draftId}`);if(!alive.current)return;loadDraft(value);setJob(null);setJobId(result.jobId);setSlotFiles({});await refresh();
  if(!result.jobId){const reconstruction=await api<{jobId:string}>(`/furniture/drafts/${result.draftId}/reconstruct`,{});setReconstructionJobId(reconstruction.jobId)}
 })}
 async function importModel(file:File|undefined){if(!file)return;await guarded(async()=>{
  if(!/\.glb$/i.test(file.name)||file.size>50*1024*1024)throw new Error('请选择50MB以内的GLB');
  const form=new FormData();form.append('file',file);
  const uploaded=await multipart<{url:string}>('/assets',form);
  const value=await api<FurnitureDraft>('/furniture/import-model',{assetUrl:uploaded.url,label:file.name.replace(/\.glb$/i,'').slice(0,100)});
  if(!alive.current)return;openGeneration.current++;loadDraft(value);setJob(null);setJobId(null);
  setMessage('模型已导入，请核对属性后保存');await refresh();
 })}
 async function saveDraft(){if(!draft||!properties)return;await guarded(async()=>{const value=await api<FurnitureDraft>(`/furniture/drafts/${draft.id}/save`,{expectedVersion:draft.version,properties:completeFurnitureProperties(properties,catalog)});if(alive.current){setDraft(value);setProperties(clone(value.properties));setDirty(false);pendingPublish.current=null;requestId.current=crypto.randomUUID();setMessage('草稿已保存')}await refresh()})}
 const modelProperties=useMemo(()=>properties?completeFurnitureProperties(properties,catalog):null,[properties,catalog]);
 const preview=useMemo<Item|null>(()=>{
  if(!modelProperties||!draft?.modelUrl&&(!modelProperties.category||!modelProperties.width||!modelProperties.depth||!modelProperties.height))return null;
  const snapshot={...modelProperties,version:1,label:modelProperties.label||'待确认家具',category:modelProperties.category||'chair',width:modelProperties.width||1,depth:modelProperties.depth||1,height:modelProperties.height||1,photoUrls:draft?.photoUrls||[],frontDirection:modelProperties.frontDirection||'positive_z',dimensionsConfirmed:true as const};
  return {id:'furniture-preview',label:snapshot.label,category:snapshot.category,width:snapshot.width,depth:snapshot.depth,height:snapshot.height,x:0,z:0,rotation:0,keep:true,locked:false,source:'brought',assetUrl:draft?.modelUrl,furnitureSnapshot:snapshot};
 },[modelProperties,draft?.photoUrls,draft?.modelUrl]);
 async function publish(){if(!draft||!modelProperties||!preview||!modelLoaded)return;await guarded(async()=>{
  let pending=pendingPublish.current;
  if(!pending){
   const saved=await api<FurnitureDraft>(`/furniture/drafts/${draft.id}/save`,{expectedVersion:draft.version,properties:modelProperties});
   if(alive.current){setDraft(saved);setProperties(clone(saved.properties));setDirty(false)}
   if(!saved.modelUrl)throw new Error('请先生成模型');
   pending={draftId:draft.id,expectedVersion:saved.version,assetUrl:saved.modelUrl,requestId:requestId.current};pendingPublish.current=pending;
  }
  await api<FurnitureAsset>(`/furniture/drafts/${pending.draftId}/publish`,{requestId:pending.requestId,expectedVersion:pending.expectedVersion,assetUrl:pending.assetUrl,confirmations:publishConfirmations});
  if(alive.current){setDraft(null);setProperties(null);setJob(null);pendingPublish.current=null}await refresh();
 })}
 async function retry(){if(!draft)return;await guarded(async()=>{const result=await api<{jobId:string}>(`/furniture/drafts/${draft.id}/retry`,{});setJob(null);setJobId(result.jobId)})}
 async function regenerate(){if(!draft)return;await guarded(async()=>{const result=await api<{jobId:string}>(`/furniture/drafts/${draft.id}/reconstruct`,{});setReconstructionJobId(result.jobId);setReconstructionJob(null)})}
 async function editAsset(asset:FurnitureAsset){await guarded(async()=>{const value=await api<FurnitureDraft>(`/furniture/${asset.id}/edit`,{});openGeneration.current++;loadDraft(value);setJob(null);setJobId(null);await refresh()})}
 async function deleteAsset(asset:FurnitureAsset){
  if(!window.confirm(`从家具库删除“${asset.snapshot.label}”？已加入房间和已保存方案中的家具会保留。`))return;
  await guarded(async()=>{
   openGeneration.current++;
   try{await api(`/furniture/${asset.id}?expectedVersion=${asset.version}`,undefined,'DELETE')}catch(error){await refresh().catch(()=>{});throw error}
   if(alive.current){
    setAssets(previous=>previous.filter(value=>value.id!==asset.id));
    setDrafts(previous=>previous.filter(value=>value.editingAssetId!==asset.id&&value.publishedAssetId!==asset.id));
    if(draft?.editingAssetId===asset.id||draft?.publishedAssetId===asset.id)clearEditor();
    setMessage(`已从家具库删除“${asset.snapshot.label}”。已加入房间和已保存方案中的家具仍保留。`);
   }
   await refresh();
  });
 }
 async function deleteDraft(value:FurnitureDraft){
  const name=value.properties.label||'未命名家具';
  if(!window.confirm(`删除草稿“${name} · ${value.id.slice(0,8)}”？该草稿中的未保存修改也会丢弃，已确认家具会保留。`))return;
  await guarded(async()=>{
   // Invalidate pending draft loads and job replies before sending the deletion.
   openGeneration.current++;
   try{await api(`/furniture/drafts/${value.id}?expectedVersion=${value.version}`,undefined,'DELETE')}catch(error){await refresh().catch(()=>{});throw error}
   if(alive.current){setDrafts(previous=>previous.filter(entry=>entry.id!==value.id));if(draft?.id===value.id)clearEditor()}
   await refresh();
  });
 }
 function selectFile(view:string,file:File|undefined){
  if(!file)return;
  if(file.size>10*1024*1024||!(/\.(jpe?g|png|webp)$/i.test(file.name))){setMessage('请选择10MB以内的JPEG、PNG或WebP');return}
  setSlotFiles(previous=>({...previous,[view]:file}));setMessage('');
 }
 function closeLibrary(){if(busy)return;if(dirty&&!window.confirm('有未保存的修改，确认关闭？原草稿仍保留。'))return;onClose();}
 return <WorkspaceModal title="自有家具库 · 从图片添加" eyebrow="OWNED FURNITURE" className="furniture-library" closeLabel="关闭自有家具库" closeDisabled={busy} onClose={closeLibrary}>
  {status&&!status.reconstruction.enabled&&<div className="furniture-service offline" role="status"><span className="furniture-service-dot"/><div><span>{status.reconstruction.message}</span></div></div>}
  {(Object.values(slotFiles).some(file=>file?.name.includes('ai-completed-'))||(draft as (FurnitureDraft & {aiCompleted?:boolean})|null)?.aiCompleted)&&<p role="status">AI推测补全：输入包含生成式补齐的结构，不代表实物准确还原；尺寸请实测确认。</p>}
  <fieldset disabled={busy||!!jobId||!!reconstructionJobId} className="furniture-upload"><legend>1. 上传图片</legend><div className="furniture-upload-tabs" role="tablist"><button type="button" role="tab" aria-selected={uploadMode==='single'} className={uploadMode==='single'?'active':''} onClick={()=>setUploadMode('single')}>单视角</button><button type="button" role="tab" aria-selected={uploadMode==='multi'} className={uploadMode==='multi'?'active':''} onClick={()=>setUploadMode('multi')}>多视角</button></div><p className="furniture-upload-note">{uploadMode==='single'?'上传1张主图。':'上传主图和任意角度图。每个视角一张。'} 单张≤10MB。</p>
   <div className={`furniture-angle-panel ${uploadMode}`}>{(uploadMode==='single'?angleSlots.slice(0,1):angleSlots).map(([view,label])=><AngleSlot key={view} view={view} label={label} file={slotFiles[view]} onSelect={file=>selectFile(view,file)} onRemove={()=>setSlotFiles(previous=>{const next={...previous};delete next[view];return next})}/>)}</div>
   <button className="btn primary" disabled={!slotFiles.front||!status?.reconstruction?.enabled} onClick={submit}>上传并建模</button>
  </fieldset>
  <fieldset disabled={busy||!!jobId||!!reconstructionJobId} className="furniture-model-import"><legend>导入已有模型</legend>
   <input aria-label="上传GLB" type="file" accept=".glb" onChange={event=>{const file=event.target.files?.[0];event.target.value='';void importModel(file)}}/>
   <p>上传GLB后填写属性和尺寸。</p>
  </fieldset>
  {message&&<p className="furniture-message" role="status">{message}</p>}
  {jobId&&<p role="status">{job?.status==='processing'?'识别中…':'识别排队中…'}</p>}
  {reconstructionJobId&&<p role="status">{reconstructionJob?.status==='processing'?'模型生成中…':'模型排队中…'}</p>}
  {draft&&properties&&<fieldset ref={editorRef} disabled={busy||!!jobId} className="furniture-editor" aria-label="家具修改编辑器"><legend>2. 核对属性和模型</legend>
   {draft.modelSource?.kind==='imported_glb'&&<p className="furniture-upload-note">导入模型，请核对尺寸和朝向。{draft.modelSource.note}</p>}
   <div className="furniture-photos">{draft.photoUrls.map((url,index)=><a href={url} target="_blank" rel="noreferrer" key={url}><img src={url} alt={`家具原图 ${index+1}`}/></a>)}</div>
   {draft.recognition&&<details className="furniture-evidence"><summary>识别详情</summary><p>{draft.recognition.views.map(view=>`图${view.imageIndex+1} ${view.view}：${view.description}`).join('；')}</p>{[...draft.recognition.warnings,...draft.recognition.uncertainFields].map((text,index)=><p key={index}>{text}</p>)}</details>}
   <div className="furniture-editor-grid"><div>
    <label className="field">家具名称<input value={properties.label||''} onChange={event=>update({label:event.target.value||null})}/></label>
     <label className="field">家具类别<select aria-label="家具类别" value={properties.category||''} onChange={event=>{const category=event.target.value||null;update({category,parameters:resetCategoryParameters(category,properties.parameters),frontDirection:category?(category.includes('bed')?'negative_z':'positive_z'):null})}}><option value="">请选择类别</option>{catalog.map(value=><option key={value.category} value={value.category}>{value.label}</option>)}</select></label>
    <label className="field">细分类别<input value={properties.subtype||''} onChange={event=>update({subtype:event.target.value||null})}/></label>
     <div className="field-grid">{(['width','depth','height'] as const).map(key=><label className="field" key={key}>{{width:'宽',depth:'深',height:'高'}[key]} / m<input aria-label={`家具${{width:'宽',depth:'深',height:'高'}[key]}（米）`} type="number" step="0.01" min={key==='height'?.011:.031} max={key==='height'?10:20} value={properties[key]??''} onChange={event=>update({[key]:event.target.value===''?null:Number(event.target.value)})}/></label>)}</div>
    <label className="field">规范正面 / 床头方向<select value={properties.frontDirection||''} onChange={event=>update({frontDirection:(event.target.value||null) as FurnitureProperties['frontDirection']})}><option value="">无法判断，请核对</option><option value="positive_z">其他家具：使用面 +z</option><option value="negative_z">床：床头 -z</option></select></label>
    <label className="field">风格标签（逗号分隔）<input value={styleText} onChange={event=>{setStyleText(event.target.value);update({styleTags:event.target.value.split(/[,，]/).map(value=>value.trim()).filter(Boolean)})}}/></label>
   </div><div>{draft.modelUrl?<FurniturePreview item={preview} onModelLoaded={setModelLoaded}/>:<div className="furniture-preview" role="status" style={{display:'grid',placeContent:'center',padding:24,textAlign:'center'}}><strong>{reconstructionJobId?'混元正在生成真实模型…':'尚无生成模型'}</strong><p>{reconstructionJobId?'完成后会自动显示带纹理的三维模型，请勿重复提交。':'请查看生成状态；失败后可点击“重新生成”。'}</p></div>}</div></div>
   <details><summary>功能尺寸与使用空间（可选）</summary><p className="hint">填写后作为布局约束，单位为米；留空表示未知或使用默认建议。带显示器的书桌请填写实际台面高度。</p>
    <div className="field-grid">{([['surfaceHeight','台面高度'],['seatHeight','座面高度'],['frontUseDepth','正面使用深度'],['rearUseDepth','椅后撤深度'],['bedsideAccess','床侧使用宽度']] as const).map(([key,label])=><label className="field" key={key}>{label} / m<input aria-label={label} type="number" min="0.01" max={key.endsWith('Height')?10:5} step="0.01" value={properties.functionalProfile?.[key]??''} onChange={event=>update({functionalProfile:{...properties.functionalProfile,[key]:event.target.value===''?null:Number(event.target.value)}})}/></label>)}</div>
    <label className="field">功能参数来源说明<input value={properties.functionalProfile?.note||''} maxLength={500} onChange={event=>update({functionalProfile:{...properties.functionalProfile,note:event.target.value}})}/></label>
   </details>
   <div className="furniture-parameters">{parameterKeys(properties.category).map(key=>{
    const value=properties.parameters[key];
    if(key==='material')return <label className="field" key={key}>{parameterNames[key]}<select value={properties.parameters.material} onChange={event=>updateParameter(key,event.target.value)}>{Object.entries(materialNames).map(([code,name])=><option value={code} key={code}>{name}</option>)}</select></label>;
    if(key==='primaryColor'||key==='secondaryColor')return <label className="field" key={key}>{parameterNames[key]}<input aria-label={parameterNames[key]} type="color" value={typeof value==='string'?value:key==='primaryColor'?'#b28c65':'#e8e2d6'} onChange={event=>updateParameter(key,event.target.value)}/><button className="btn quiet" onClick={()=>updateParameter(key,null)}>使用模板</button></label>;
    if(key.startsWith('has'))return <label className="field" key={key}>{parameterNames[key]}<select value={value===null?'':String(value)} onChange={event=>updateParameter(key,event.target.value===''?null:event.target.value==='true')}><option value="">默认</option><option value="true">有</option><option value="false">无</option></select></label>;
    return <label className="field" key={key}>{parameterNames[key]}<input type="number" step={key==='seatHeightRatio'?.01:1} min={key==='seatHeightRatio'?.15:key==='shelfCount'||key==='seatCount'?1:0} max={key==='seatHeightRatio'?.8:key==='seatCount'||key==='doorCount'?8:12} value={typeof value==='number'?value:''} placeholder="默认" onChange={event=>updateParameter(key,event.target.value===''?null:Number(event.target.value))}/></label>;
   })}</div>
   <div className="furniture-actions"><button className="btn" onClick={saveDraft}>保存草稿</button>{!draft.editingAssetId&&!draft.modelSource&&<button className="btn" disabled={!!reconstructionJobId} onClick={regenerate}>重新生成</button>}{!draft.editingAssetId&&!draft.modelSource&&<button className="btn" onClick={retry}>重新识别</button>}<button className="btn primary" disabled={!preview||!modelLoaded||!draft.modelUrl||!modelProperties?.category||!modelProperties.width||!modelProperties.depth||!modelProperties.height||!!reconstructionJobId} onClick={publish}>保存到家具库</button></div>
  </fieldset>}
  <section className="furniture-saved"><div className="furniture-section-heading"><div><span className="furniture-section-kicker">LIBRARY</span><h3>已确认家具 <span className="furniture-count">{assets.length}</span></h3></div><p>选择家具即可加入房间</p></div>
   <div className="owned-furniture-grid">{assets.map(asset=><article key={asset.id} className="owned-furniture-card">
    {asset.photoUrls[0]?<img src={asset.photoUrls[0]} alt={asset.snapshot.label}/>:<LibraryModelPreview asset={asset}/>}<div className="owned-furniture-meta"><strong>{asset.snapshot.label}</strong><span>v{asset.version}</span></div><small>{asset.snapshot.width} × {asset.snapshot.depth} × {asset.snapshot.height} m</small>
    {asset.modelSource&&<small>已有GLB模型 · {Object.values(asset.snapshot.dimensionSources).some(value=>value==='template')?'含模板尺寸，未实测':'尺寸来源见修改页'}</small>}
    <div className="furniture-actions"><button className="btn primary" aria-label="加入当前房间" disabled={busy||!!jobId} onClick={()=>onAdd(asset)}>加入房间</button><button className="btn" disabled={busy||!!jobId} onClick={()=>editAsset(asset)}>修改</button><button className="btn furniture-delete" aria-label={`删除${asset.snapshot.label}`} disabled={busy||!!jobId} onClick={()=>deleteAsset(asset)}>删除</button></div>
   </article>)}</div>{!assets.length&&<p className="furniture-empty">暂无家具</p>}
  </section>
  <section className="furniture-draft-section"><div className="furniture-section-heading"><div><span className="furniture-section-kicker">DRAFTS</span><h3>草稿 <span className="furniture-count">{drafts.length}</span></h3></div></div>
   <div className="furniture-drafts">{drafts.map(value=><div className="furniture-draft" key={value.id}>
    <button className="btn furniture-draft-open" disabled={busy||!!jobId} onClick={()=>{if(dirty&&!window.confirm('放弃未保存修改并打开其他草稿？'))return;openDraft(value.id)}}>{value.properties.label||'未命名家具'} · {value.id.slice(0,8)}</button>
    <button className="btn furniture-delete" aria-label={`删除草稿${value.properties.label||'未命名家具'} · ${value.id.slice(0,8)}`} disabled={busy||!!jobId&&draft?.id!==value.id} onClick={()=>deleteDraft(draft?.id===value.id?draft:value)}>删除</button>
   </div>)}</div>
  </section>
 </WorkspaceModal>;
}

