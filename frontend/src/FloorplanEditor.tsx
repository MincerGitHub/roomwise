import {useRef,useState} from 'react';
import {DoorOpen,MousePointer2,Plus,Trash2,RectangleHorizontal,X} from 'lucide-react';
import type {FloorOpening,Room,WallSegment} from './types';
import {resizeRoom} from './RoomParameterEditor';

type Point={x:number;z:number};
type Mode='select'|'wall'|'door'|'window';
const id=()=>crypto.randomUUID();

export default function FloorplanEditor({room,onClose,onSave}:{room:Room;onClose:()=>void;onSave:(room:Room)=>void}){
 const [draft,setDraft]=useState(()=>structuredClone(room));
 const [mode,setMode]=useState<Mode>('select');
 const [selected,setSelected]=useState<string|null>(null);
 const [start,setStart]=useState<Point|null>(null);
 const [width,setWidth]=useState(room.width.toFixed(2));
 const [depth,setDepth]=useState(room.depth.toFixed(2));
 const [height,setHeight]=useState(room.height.toFixed(2));
 const [thickness,setThickness]=useState((room.wallSegments?.[0]?.thickness??.12).toFixed(2));
 const svg=useRef<SVGSVGElement>(null);
 const walls=draft.wallSegments||[],openings=draft.openings||[];
 const pad=.3,stroke=Math.max(draft.width,draft.depth)*.012;
 function point(e:React.PointerEvent):Point{const element=svg.current!,p=element.createSVGPoint();p.x=e.clientX;p.y=e.clientY;const q=p.matrixTransform(element.getScreenCTM()!.inverse());return {x:q.x,z:q.y}}
 function snap(p:Point):Point{let nearest=p,best=.15;for(const wall of walls){const dx=wall.x2-wall.x1,dz=wall.z2-wall.z1,len=dx*dx+dz*dz;if(!len)continue;const t=Math.max(0,Math.min(1,((p.x-wall.x1)*dx+(p.z-wall.z1)*dz)/len)),q={x:wall.x1+t*dx,z:wall.z1+t*dz},distance=Math.hypot(p.x-q.x,p.z-q.z);if(distance<best){nearest=q;best=distance}}return nearest}
 function addWall(p:Point){p=snap(p);if(!start){setStart(p);return}if(Math.hypot(p.x-start.x,p.z-start.z)>.1){const horizontal=Math.abs(p.x-start.x)>=Math.abs(p.z-start.z),end=snap({x:horizontal?p.x:start.x,z:horizontal?start.z:p.z});const wall:WallSegment={id:id(),x1:start.x,z1:start.z,x2:horizontal?end.x:start.x,z2:horizontal?start.z:end.z,thickness:Number(thickness)||.12,height:draft.height};setDraft({...draft,wallSegments:[...walls,wall]});setSelected(wall.id)}setStart(null)}
 function wallClick(e:React.PointerEvent,wall:WallSegment){e.stopPropagation();if(mode==='select'){setSelected(wall.id);return}if(mode==='wall'){addWall(point(e));return}const p=point(e),dx=wall.x2-wall.x1,dz=wall.z2-wall.z1,len=Math.hypot(dx,dz),position=((p.x-wall.x1)*dx+(p.z-wall.z1)*dz)/len,width=Math.min(mode==='door'?.9:1.2,len);const opening:FloorOpening={id:id(),kind:mode,wallId:wall.id,offset:Math.max(0,Math.min(len-width,position-width/2)),width,sillHeight:mode==='door'?0:.9,height:mode==='door'?2.1:1.2};setDraft({...draft,openings:[...openings,opening]});setSelected(opening.id)}
 function remove(){if(!selected)return;setDraft({...draft,wallSegments:walls.filter(w=>w.id!==selected),openings:openings.filter(o=>o.id!==selected&&o.wallId!==selected)});setSelected(null)}
 const selectedOpening=openings.find(o=>o.id===selected);
 const selectedWall=walls.find(w=>w.id===selected);
 function changeOpening(values:Partial<FloorOpening>){setDraft({...draft,openings:openings.map(o=>o.id===selected?{...o,...values}:o)})}
 function changeWall(values:Partial<WallSegment>){setDraft({...draft,wallSegments:walls.map(w=>w.id===selected?{...w,...values}:w)})}
 return <div className="modal-backdrop"><section className="modal floorplan-editor" role="dialog" aria-modal="true" aria-label="校对户型"><div className="modal-heading"><h2>校对户型</h2><button className="icon-btn" aria-label="关闭" onClick={onClose}><X size={18}/></button></div>
  <div className="floorplan-toolbar" role="group" aria-label="户型工具">{([['select','选择',MousePointer2],['wall','墙',Plus],['door','门',DoorOpen],['window','窗',RectangleHorizontal]] as const).map(([value,label,Icon])=><button className="btn" aria-pressed={mode===value} key={value} onClick={()=>{setMode(value);setStart(null)}}><Icon size={16}/>{label}</button>)}<button className="btn" disabled={!selected} onClick={remove}><Trash2 size={16}/>删除</button></div>
  {draft.measurements&&<p className="hint">标注识别：宽 {draft.measurements.width??'未识别'} m，进深 {draft.measurements.depth??'未识别'} m；墙厚估算 {draft.measurements.wallThickness??'未估出'} m。请对照原图核对房间、墙体与门窗。</p>}
  <div className="floorplan-editor-body"><svg ref={svg} viewBox={`${-pad} ${-pad} ${draft.width+pad*2} ${draft.depth+pad*2}`} aria-label="户型平面图" onPointerDown={e=>{if(mode==='wall')addWall(point(e));else setSelected(null)}}>
   <rect x={0} y={0} width={draft.width} height={draft.depth} fill="#f7f8f5"/>
   {walls.map(w=><line key={w.id} x1={w.x1} y1={w.z1} x2={w.x2} y2={w.z2} stroke={selected===w.id?'#cb733d':'#414d49'} strokeWidth={Math.max(w.thickness,stroke)} onPointerDown={e=>wallClick(e,w)}/>)}
   {openings.map(o=>{const w=walls.find(w=>w.id===o.wallId);if(!w)return null;const dx=w.x2-w.x1,dz=w.z2-w.z1,len=Math.hypot(dx,dz),x=w.x1+dx*(o.offset+o.width/2)/len,z=w.z1+dz*(o.offset+o.width/2)/len;return <line key={o.id} x1={x-dx*o.width/(2*len)} y1={z-dz*o.width/(2*len)} x2={x+dx*o.width/(2*len)} y2={z+dz*o.width/(2*len)} stroke={selected===o.id?'#e38342':o.kind==='door'?'#faf9f2':'#72b6c5'} strokeWidth={Math.max(w.thickness,stroke)*1.3} onPointerDown={e=>{e.stopPropagation();setMode('select');setSelected(o.id)}}/>})}
   {start&&<circle cx={start.x} cy={start.z} r={stroke} fill="#d86c3c"/>}
  </svg><div className="floorplan-editor-details">{draft.referenceImageUrl&&<img src={draft.referenceImageUrl} alt="户型图"/>}<label className="field">房屋实际宽度 / m<input type="number" min="1" max="100" step=".01" value={width} onChange={e=>setWidth(e.target.value)}/></label><button className="btn" onClick={()=>{const n=Number(width);if(n>0.5&&n<=100){const scale=n/draft.width;setDraft(resizeRoom(draft,{width:n,depth:draft.depth*scale,height:draft.height}))}}}>设置比例</button>{selectedOpening&&<><label className="field">距墙起点 / m<input type="number" min="0" step=".05" value={selectedOpening.offset} onChange={e=>changeOpening({offset:Math.max(0,Number(e.target.value))})}/></label><label className="field">宽度 / m<input type="number" min=".05" step=".05" value={selectedOpening.width} onChange={e=>changeOpening({width:Math.max(.05,Number(e.target.value))})}/></label><label className="field">底部高度 / m<input type="number" min="0" step=".05" value={selectedOpening.sillHeight} onChange={e=>changeOpening({sillHeight:Math.max(0,Number(e.target.value))})}/></label><label className="field">洞口高度 / m<input type="number" min=".05" step=".05" value={selectedOpening.height} onChange={e=>changeOpening({height:Math.max(.05,Number(e.target.value))})}/></label></>}</div></div>
  {selectedWall&&<div className="floorplan-wall-fields">{([['x1','起点 X'],['z1','起点 Z'],['x2','终点 X'],['z2','终点 Z'],['thickness','墙厚']] as const).map(([key,label])=><label className="field" key={key}>{label} / m<input type="number" step=".05" value={selectedWall[key]} onChange={e=>changeWall({[key]:Number(e.target.value)})}/></label>)}</div>}
  <div className="floorplan-wall-fields"><label className="field">房屋实际进深 / m<input type="number" min="1" max="100" step=".01" value={depth} onChange={e=>setDepth(e.target.value)}/></label><button className="btn" onClick={()=>{const n=Number(depth);if(n>.5&&n<=100)setDraft(resizeRoom(draft,{width:draft.width,depth:n,height:draft.height}))}}>设置进深</button><label className="field">层高 / m<input type="number" min="1.5" max="10" step=".01" value={height} onChange={e=>setHeight(e.target.value)}/></label><button className="btn" onClick={()=>{const n=Number(height);if(n>1.5&&n<=10)setDraft({...draft,height:n,wallSegments:walls.map(w=>({...w,height:n}))})}}>设置层高</button><label className="field">统一墙厚 / m<input type="number" min=".04" max="1" step=".01" value={thickness} onChange={e=>setThickness(e.target.value)}/></label><button className="btn" onClick={()=>{const n=Number(thickness);if(n>.03&&n<=1)setDraft({...draft,wallSegments:walls.map(w=>({...w,thickness:n}))})}}>设置墙厚</button></div>
  <div className="modal-actions"><button className="btn" onClick={onClose}>取消</button><button className="btn primary" onClick={()=>onSave(draft)}>应用</button></div>
 </section></div>;
}
