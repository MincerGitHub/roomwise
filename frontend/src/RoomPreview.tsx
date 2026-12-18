import {lazy,Suspense,useCallback,useEffect,useRef,useState,type ComponentProps,type ReactNode} from 'react';
import {Box,Check,ChevronRight,Expand,Layers,Palette,PanelLeftClose,PanelLeftOpen,Grid2X2,LockKeyhole,Maximize2,Minimize2,RotateCcw,Settings2,ShieldCheck,X} from 'lucide-react';
import SurfacePalette from './SurfacePalette';
import type {FinishChanges} from './surfaceColors';
import type {Candidate,Item} from './types';

const SceneView=lazy(()=>import('./SceneView'));

type Props=Omit<ComponentProps<typeof SceneView>,'finishPreview'|'top'|'editable'|'inside'|'onToggleInside'> & {
 onApplyFinishes:(changes:FinishChanges)=>boolean;
 candidate:Candidate|null;
 candidates:Candidate[];
 selected?:Item;
 status:string;
 toolsOpen:boolean;
 canUndo:boolean;
 onUndo:()=>void;
 onClose:()=>void;
 fullscreen:boolean;
 onToggleFullscreen:()=>void;
 onToggleTools:()=>void;
 onSwitch:(candidate:Candidate)=>void;
 onApply:(candidate:Candidate)=>void;
 checks:ReactNode;
 busy:boolean;
 applyDisabled:boolean;
 readOnly?:boolean;
 children:ReactNode;
};

export default function RoomPreview({candidate,candidates,selected,status,toolsOpen,canUndo,onUndo,onClose,fullscreen,onToggleFullscreen,onToggleTools,onSwitch,onApply,checks,busy,applyDisabled,readOnly,children,onEditRoom,onApplyFinishes,...sceneProps}:Props){
 const stageRef=useRef<HTMLElement>(null);
 const [draft,setDraft]=useState<FinishChanges>();
 const [mode,setMode]=useState<'color'|'texture'>('color');
 const closePalette=useCallback(()=>setDraft(undefined),[]);
 function togglePalette(next:typeof mode){
  if(draft&&next===mode)return closePalette();
  setMode(next);
  setDraft(draft??{});
 }
 useEffect(closePalette,[closePalette,candidate,readOnly,sceneProps.scene.id,sceneProps.scene.activeRoomId,busy]);
 const [top,setTop]=useState(false);
 const [inside,setInside]=useState(false);
 const activeIndex=candidates.findIndex(item=>item.id===candidate?.id);

 const compactHeader=fullscreen&&!candidate;
 const sceneActions=<div className="scene-actions">
     <div className="view-switch" role="group" aria-label="观察视角">
      <button className={!top?'active':''} aria-pressed={!top} onClick={()=>setTop(false)}><Box size={15}/>三维</button>
      <button className={top?'active':''} aria-pressed={top} onClick={()=>{setTop(true);if(inside)setInside(false)}}><Grid2X2 size={15}/>俯视</button>
     </div>
     <div className="canvas-tools">
      {!candidate&&<button title="撤销" aria-label="撤销" disabled={!canUndo} onClick={onUndo}><RotateCcw size={18}/></button>}
      <button title="房间参数" aria-label="编辑房间参数" disabled={busy} onClick={onEditRoom}><Settings2 size={18}/></button>
      <button title="重新适配视图" aria-label="重新适配视图" onClick={()=>stageRef.current?.querySelector('.scene-canvas')?.dispatchEvent(new Event('roomwise-fit'))}><Maximize2 size={18}/></button>
     </div>
    </div>;
 return <section className="room-preview" aria-labelledby="room-preview-title">
  <div className={`preview-layout ${candidate?'has-candidates':''}`}>
   <header className="preview-banner">
    {fullscreen&&<button type="button" className="btn quiet panel-toggle" aria-expanded={toolsOpen} aria-controls="workspace-editor-tools" aria-label={toolsOpen?'收起编辑面板':'展开编辑面板'} title={toolsOpen?'收起编辑面板':'展开编辑面板'} onClick={onToggleTools}>
     {toolsOpen?<PanelLeftClose size={18}/>:<PanelLeftOpen size={18}/>}
    </button>}
    <h2 id="room-preview-title">{candidate?`${candidate.scope==='house'?'全屋方案':'方案'} ${activeIndex+1}`:readOnly?'全屋预览':'房间预览'}</h2>
    {compactHeader&&sceneActions}
    <div className="preview-header-actions">
     {candidate&&<><button className="btn quiet" disabled={busy} onClick={onClose}><X size={16}/>{candidate.scope==='house'?'返回当前全屋':'返回当前布局'}</button><button className="btn primary" disabled={busy||applyDisabled} onClick={()=>onApply(candidate)}><Check size={16}/>{candidate.scope==='house'?'应用全屋方案':candidate.scope==='room'?'应用当前房间方案':'应用此方案'}</button></>}
     {!candidate&&<>
      <button type="button" className="btn quiet finish-toggle" title="地板和墙面配色" aria-expanded={!!draft&&mode==='color'} disabled={busy} onClick={()=>togglePalette('color')}><Palette size={17}/>配色</button>
      <button type="button" className="btn quiet finish-toggle" title="地板和墙面纹理" aria-expanded={!!draft&&mode==='texture'} disabled={busy} onClick={()=>togglePalette('texture')}><Layers size={17}/>纹理</button>
     </>}
     <button className="btn quiet" aria-label={fullscreen?'退出全屏':'全屏预览'} aria-pressed={fullscreen} onClick={onToggleFullscreen}>{fullscreen?<Minimize2 size={17}/>:<Expand size={17}/>}<span>{fullscreen?'退出全屏':'全屏'}</span></button>
    </div>
   </header>
   <section ref={stageRef} className="viewport preview-viewport" aria-label="房间布局画布">
    {!compactHeader&&sceneActions}
    <Suspense fallback={<p className="preview-loading" role="status">正在加载三维视图…</p>}>
     <SceneView {...sceneProps} finishPreview={draft} top={top} cutaway={!readOnly} editable={!candidate&&!readOnly} inside={inside} onToggleInside={()=>setInside(!inside)} onEditRoom={onEditRoom}/>
    </Suspense>
    {selected&&<div className="selected-label">{selected.label}{selected.locked&&<LockKeyhole size={14} aria-label="已锁定"/>}</div>}
   </section>
   {draft&&!candidate&&<SurfacePalette mode={mode} scene={sceneProps.scene} wholeHouse={!!readOnly} changes={draft} onChange={setDraft} onCancel={closePalette} onApply={()=>{if(onApplyFinishes(draft))closePalette()}}/>}
   {candidate&&<aside className="preview-candidates" aria-label="候选布局">
    <h3>切换方案</h3>
    <div className="preview-options" role="group" aria-label="切换方案">
     {candidates.map((item,index)=><button type="button" key={item.id} className="btn preview-option" disabled={busy} aria-pressed={item.id===candidate.id} onClick={()=>onSwitch(item)}>
      <span>方案 {index+1}</span>{item.id===candidate.id&&<Check size={16} aria-hidden="true"/>}
     </button>)}
    </div>
    <details className="preview-inspection">
     <summary><ShieldCheck size={17}/><span>{status}</span><ChevronRight size={15} aria-hidden="true"/></summary>
     <div className="preview-check-details" aria-label="预览检查详情">{checks}</div>
    </details>
   </aside>}
  </div>
  {children}
 </section>;
}
