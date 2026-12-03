import {useEffect,useId,useRef,useState} from 'react';
import {ArrowRight,Check,FileImage,House,LoaderCircle,ScanLine,UploadCloud,X} from 'lucide-react';
import './floorplan-upload.css';

type Props={initialFile?:File|null;onClose:()=>void;onRecognize:(file:File)=>Promise<void>};

export default function FloorplanUpload({initialFile,onClose,onRecognize}:Props){
 const dialog=useRef<HTMLDialogElement>(null),input=useRef<HTMLInputElement>(null),title=useId();
 const [file,setFile]=useState<File|null>(null),[url,setUrl]=useState(''),[error,setError]=useState('');
 const [invalidFile,setInvalidFile]=useState(false);
 const [pending,setPending]=useState(false),[dragging,setDragging]=useState(false),[seconds,setSeconds]=useState(0);
 function choose(candidate?:File){
  if(!candidate||pending)return;
  if(!/\.(png|jpe?g|webp)$/i.test(candidate.name)){setInvalidFile(true);setError('请选择 JPG、PNG 或 WebP 格式的户型图。');return;}
  if(candidate.size>20*1024*1024){setInvalidFile(true);setError('图片不能超过 20 MB，请缩小后重试。');return;}
  if(!candidate.size){setInvalidFile(true);setError('图片内容为空，请重新选择。');return;}
  setError('');setInvalidFile(false);setFile(candidate);
 }
 useEffect(()=>{if(initialFile)choose(initialFile);},[]);
 useEffect(()=>{if(!file){setUrl('');return;}const source=URL.createObjectURL(file);setUrl(source);return()=>URL.revokeObjectURL(source);},[file]);
 useEffect(()=>{const modal=dialog.current!;modal.showModal();return()=>modal.close();},[]);
 useEffect(()=>{if(!pending)return;setSeconds(0);const start=Date.now(),timer=setInterval(()=>setSeconds(Math.floor((Date.now()-start)/1000)),1000);return()=>clearInterval(timer);},[pending]);
 return <dialog ref={dialog} className="floorplan-upload-dialog" aria-labelledby={title} onCancel={event=>{if(pending)event.preventDefault();else onClose();}} onClick={event=>{if(event.target===event.currentTarget&&!pending)onClose();}}>
  <div className="floorplan-upload-heading"><span className="floorplan-upload-mark"><ScanLine size={23}/></span><div><span className="upload-eyebrow">从平面到空间</span><h2 id={title}>上传户型图</h2></div><button type="button" className="icon-btn" aria-label="关闭户型图上传" disabled={pending} onClick={onClose}><X size={19}/></button></div>
  <p className="floorplan-upload-intro">识别房间、墙体与门窗，生成可编辑的全屋结构。</p>
  <ol className="floorplan-upload-steps" aria-label="户型图建模进度">
   <li className={file?'complete':'current'} aria-current={!file?'step':undefined}><span className="upload-step-index" aria-hidden="true">{file?<Check size={12}/>:1}</span><span>选择图纸</span></li>
   <li className={file?'current':''} aria-current={file?'step':undefined}><span className="upload-step-index" aria-hidden="true">2</span><span>识别结构</span></li>
   <li><span className="upload-step-index" aria-hidden="true">3</span><span>校对尺寸</span></li>
  </ol>
  <div className={`floorplan-dropzone${dragging?' dragging':''}${file?' has-file':''}`} onDragOver={event=>{event.preventDefault();if(!pending)setDragging(true);}} onDragLeave={()=>setDragging(false)} onDrop={event=>{event.preventDefault();setDragging(false);choose(event.dataTransfer.files[0]);}}>
   {file?<><div className="floorplan-selected-preview">{url&&<img src={url} alt="待识别的户型图" onError={()=>{setInvalidFile(true);setError('图片无法读取，请重新选择清晰完整的户型图。');}}/>}</div><div className="floorplan-selected-file"><FileImage size={17}/><div><strong title={file.name}>{file.name}</strong><small>{file.size<1024*1024?`${Math.ceil(file.size/1024)} KB`:`${(file.size/1024/1024).toFixed(1)} MB`}</small></div><button className="text-btn" type="button" disabled={pending} onClick={()=>input.current?.click()}>重新选择</button></div></>:<button type="button" className="floorplan-pick" onClick={()=>input.current?.click()}><span className="upload-image-icon"><UploadCloud size={31} strokeWidth={1.4}/></span><strong>拖入户型图，或点击选择</strong><span>JPG、PNG、WebP · 最大 20 MB</span></button>}
   {pending&&<div className="floorplan-recognizing" role="status"><LoaderCircle size={25} className="spin"/><strong>正在识别房间与门窗</strong><span>{seconds<20?'图纸已提交，请稍候…':`已等待 ${seconds} 秒，复杂户型需要更长时间`}</span></div>}
  </div>
  {error&&<p className="floorplan-upload-error" role="alert">{error}</p>}
  <div className="floorplan-upload-guidance"><House size={18}/><p>使用清晰、完整的平面图。识别后可调整墙体、门窗和实际尺寸，再开始家具布局。</p></div>
  <div className="floorplan-upload-footer"><button className="btn" type="button" disabled={pending} onClick={onClose}>取消</button><button className="btn primary" type="button" disabled={!file||pending||invalidFile} onClick={async()=>{if(!file||pending)return;setPending(true);setError('');try{await onRecognize(file);}catch(failure){setError(failure instanceof Error?failure.message:String(failure));}finally{setPending(false);}}}>{pending?<><LoaderCircle size={15} className="spin"/>正在识别…</>:<>{error&&!invalidFile?'重新识别':'识别并生成'}<ArrowRight size={15}/></>}</button></div>
  <input ref={input} type="file" hidden accept=".jpg,.jpeg,.png,.webp" aria-label="选择户型图文件" disabled={pending} onChange={event=>{choose(event.target.files?.[0]);event.target.value='';}}/>
 </dialog>;
}
