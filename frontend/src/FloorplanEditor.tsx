import {useRef,useState,useEffect} from 'react';
import {DoorOpen,Hand,MousePointer2,Plus,RectangleHorizontal,Redo2,Trash2,Undo2,ZoomIn,ZoomOut,X,Shapes} from 'lucide-react';
import type {FloorOpening,Room,WallSegment} from './types';
import {resizeRoom} from './RoomParameterEditor';

type Point={x:number;z:number};
type Mode='select'|'wall'|'door'|'window'|'pan'|'space';
type Viewport={x:number;y:number;width:number;height:number};
type Drag={kind:'pan';origin:Point;viewport:Viewport}|{kind:'wall'|'opening';origin:Point;wallId:string;openingId?:string;offset?:number;base:Room}|{kind:'node';origin:Point;node:Point;axis:'x'|'z';base:Room}|{kind:'space-node'|'room-node';origin:Point;spaceId?:string;index:number;base:Room};
const id=()=>crypto.randomUUID();
const distance=(a:Point,b:Point)=>Math.hypot(a.x-b.x,a.z-b.z);
const clamp=(value:number,min:number,max:number)=>Math.max(min,Math.min(max,value));
const endpoints=(wall:WallSegment)=>[{x:wall.x1,z:wall.z1},{x:wall.x2,z:wall.z2}];
function moveNode(base:Room,node:Point,axis:'x'|'z',delta:number):Room{
 const walls=base.wallSegments||[],moved=new Map(walls.map(w=>[w.id,{...w}])),queue=[node],visited:Point[]=[],shifted=new Set<string>();
 while(queue.length){
  const current=queue.shift()!;if(visited.some(point=>distance(point,current)<.1))continue;visited.push(current);
  for(const wall of walls){
   const horizontal=Math.abs(wall.x2-wall.x1)>=Math.abs(wall.z2-wall.z1),points=endpoints(wall),matches=[0,1].filter(index=>distance(points[index],current)<.1);
   if(!matches.length)continue;
   const alongWall=(axis==='x'&&!horizontal)||(axis==='z'&&horizontal),next=moved.get(wall.id)!;
   if(alongWall){
    if(shifted.has(wall.id))continue;shifted.add(wall.id);
    if(axis==='x'){next.x1+=delta;next.x2+=delta}else{next.z1+=delta;next.z2+=delta}
    const other=points[matches[0]===0?1:0];queue.push(other);
   }else for(const index of matches){
    if(axis==='x')next[index===0?'x1':'x2']=current.x+delta;
    else next[index===0?'z1':'z2']=current.z+delta;
   }
  }
 }
 return {...base,wallSegments:walls.map(w=>moved.get(w.id)!)};
}
function fitViewport(room:Room,aspect=1.55):Viewport{
 const points:number[][]=[];
 for(const wall of room.wallSegments||[])points.push([wall.x1,wall.z1],[wall.x2,wall.z2]);
 for(const space of room.spaces||[])points.push(...space.polygon);
 if(room.polygon)points.push(...room.polygon);
 if(!points.length){const width=Math.max(.5,room.width),height=Math.max(.5,room.depth),target=Math.max(.6,aspect);return width/height<target?{x:0,y:(height-width/target)/2,width:width,height:width/target}:{x:(width-height*target)/2,y:0,width:height*target,height};}
 const xs=points.map(point=>point[0]),zs=points.map(point=>point[1]);
 const minX=Math.min(...xs),maxX=Math.max(...xs),minZ=Math.min(...zs),maxZ=Math.max(...zs);
 let width=Math.max(.5,maxX-minX),height=Math.max(.5,maxZ-minZ),target=Math.max(.6,aspect);
 if(width/height<target)width=height*target;else height=width/target;
 const centerX=(minX+maxX)/2,centerZ=(minZ+maxZ)/2,margin=Math.max(width,height)*.12;
 return {x:centerX-width/2-margin,y:centerZ-height/2-margin,width:width+margin*2,height:height+margin*2};
}
function gridTicks(start:number,end:number,step=.1){
 const first=Math.floor(start/step)-1,last=Math.ceil(end/step)+1;
 return Array.from({length:Math.max(0,last-first+1)},(_,index)=>Number(((first+index)*step).toFixed(4)));
}
function isMajorTick(value:number){return Math.abs(value-Math.round(value))<1e-5}
function niceScaleLength(maxLength:number){
 if(!Number.isFinite(maxLength)||maxLength<=0)return 1;
 const power=10**Math.floor(Math.log10(maxLength)),normalized=maxLength/power;
 return (normalized>=5?5:normalized>=2?2:1)*power;
}

export default function FloorplanEditor({room,onClose,onSave}:{room:Room;onClose:()=>void;onSave:(room:Room)=>void|boolean|Promise<void|boolean>}){
 const [draft,setDraft]=useState(()=>structuredClone(room));
 const draftRef=useRef(draft);
 const history=useRef<Room[]>([structuredClone(room)]);
 const historyIndex=useRef(0);
 const [historyVersion,setHistoryVersion]=useState(0);
 const [mode,setMode]=useState<Mode>('select');
 const [selected,setSelected]=useState<string|null>(null);
 const [selectedRoom,setSelectedRoom]=useState<string|null>(null);
 const [start,setStart]=useState<Point|null>(null);
 const [drawingPoints,setDrawingPoints]=useState<Point[]>([]);
 const [selectedVertex,setSelectedVertex]=useState<{target:'space'|'room';spaceId?:string;index:number}|null>(null);
 const [viewport,setViewport]=useState(()=>fitViewport(room));
 const [canvasSize,setCanvasSize]=useState({width:0,height:0});
 const [snapToGrid,setSnapToGrid]=useState(true);
 const [showBackground,setShowBackground]=useState(false);
 const [backgroundOpacity,setBackgroundOpacity]=useState(.22);
 const [saving,setSaving]=useState(false);
 const [saveError,setSaveError]=useState('');
 const [width,setWidth]=useState(room.width.toFixed(2));
 const [depth,setDepth]=useState(room.depth.toFixed(2));
 const [height,setHeight]=useState(room.height.toFixed(2));
 const [thickness,setThickness]=useState((room.wallSegments?.[0]?.thickness??.12).toFixed(2));
 const svg=useRef<SVGSVGElement>(null);
 const canvasFrame=useRef<HTMLDivElement>(null);
 const didInitialFit=useRef(false);
 const drag=useRef<Drag|null>(null);
 const spacePressed=useRef(false);
 const walls=draft.wallSegments||[],openings=draft.openings||[],spaces=draft.spaces||[],imageBounds=draft.referenceImageBounds;
 const selectedOpening=openings.find(o=>o.id===selected);
 const selectedWall=walls.find(w=>w.id===selected);
 const activeSpace=spaces.find(space=>space.id===selectedRoom);
 const pad=Math.max(viewport.width,viewport.height)*.014;
 const wallThickness=walls.length?[...walls].sort((a,b)=>a.thickness-b.thickness)[Math.floor(walls.length/2)].thickness:.12;
 const stroke=wallThickness,labelSize=stroke*1.5;
 const scaleLength=niceScaleLength(viewport.width*.24);
 const scaleBarWidth=canvasSize.width?clamp(scaleLength/viewport.width*canvasSize.width,48,180):96;
 const viewportLeft=viewport.x-pad,viewportRight=viewport.x+viewport.width+pad,viewportTop=viewport.y-pad,viewportBottom=viewport.y+viewport.height+pad;

 function setWorking(next:Room){draftRef.current=next;setDraft(next)}
 function change(next:Room){const snapshot=structuredClone(next),entries=history.current.slice(0,historyIndex.current+1);entries.push(snapshot);history.current=entries;historyIndex.current=entries.length-1;setHistoryVersion(v=>v+1);setWorking(snapshot)}
 function undo(){if(historyIndex.current===0)return;historyIndex.current--;setHistoryVersion(v=>v+1);setWorking(structuredClone(history.current[historyIndex.current]))}
 function redo(){if(historyIndex.current>=history.current.length-1)return;historyIndex.current++;setHistoryVersion(v=>v+1);setWorking(structuredClone(history.current[historyIndex.current]))}
 function svgPoint(e:React.PointerEvent|React.WheelEvent):Point{const element=svg.current!,p=element.createSVGPoint();p.x=e.clientX;p.y=e.clientY;const q=p.matrixTransform(element.getScreenCTM()!.inverse());return {x:q.x,z:q.y}}
 function startPan(e:React.PointerEvent){drag.current={kind:'pan',origin:{x:e.clientX,z:e.clientY},viewport};(e.currentTarget as SVGElement).setPointerCapture(e.pointerId);e.preventDefault()}
 function fit(){setViewport(fitViewport(draftRef.current,canvasSize.width&&canvasSize.height?canvasSize.width/canvasSize.height:1.55))}
 function snapPoint(point:Point,room=draftRef.current){return {x:clamp(snapToGrid?Math.round(point.x*10)/10:point.x,0,room.width),z:clamp(snapToGrid?Math.round(point.z*10)/10:point.z,0,room.depth)}}
 function zoomAt(point:Point,factor:number){setViewport(v=>{const width=Math.max(.3,Math.min(draftRef.current.width*6,v.width*factor)),height=Math.max(.3,Math.min(draftRef.current.depth*6,v.height*factor)),rx=(point.x-v.x)/v.width,rz=(point.z-v.y)/v.height;return {x:point.x-rx*width,y:point.z-rz*height,width,height}})}
 function snap(p:Point){let nearest=p,best=.15;for(const wall of walls){const dx=wall.x2-wall.x1,dz=wall.z2-wall.z1,len=dx*dx+dz*dz;if(!len)continue;const t=Math.max(0,Math.min(1,((p.x-wall.x1)*dx+(p.z-wall.z1)*dz)/len)),q={x:wall.x1+t*dx,z:wall.z1+t*dz},d=distance(p,q);if(d<best){nearest=q;best=d}}return nearest}
 function addSpacePoint(p:Point){const point=snapPoint(p);setDrawingPoints(points=>[...points,point])}
 function finishSpace(){const points=drawingPoints;if(points.length<3)return;const area=Math.abs(points.reduce((sum,point,index)=>{const next=points[(index+1)%points.length];return sum+point.x*next.z-next.x*point.z},0))/2;if(area<.25)return;const space={id:id(),name:`房间${spaces.length+1}`,type:'未标注',polygon:points.map(point=>[point.x,point.z])};change({...draftRef.current,spaces:[...(draftRef.current.spaces||[]),space],polygon:null,topology:null});setDrawingPoints([]);setMode('select');setSelectedRoom(space.id)}
 function addWall(p:Point){p=snap(snapPoint(p));if(!start){setStart(p);return}const horizontal=Math.abs(p.x-start.x)>=Math.abs(p.z-start.z),end=horizontal?{x:p.x,z:start.z}:{x:start.x,z:p.z};if(distance(end,start)>.1){const wall:WallSegment={id:id(),x1:start.x,z1:start.z,x2:end.x,z2:end.z,thickness:Number(thickness)||.12,height:draft.height};change({...draft,wallSegments:[...walls,wall]});setSelected(wall.id)}setStart(null)}
 function addOpening(e:React.PointerEvent,wall:WallSegment,kind:'door'|'window'){e.stopPropagation();const p=svgPoint(e),dx=wall.x2-wall.x1,dz=wall.z2-wall.z1,len=Math.hypot(dx,dz),position=((p.x-wall.x1)*dx+(p.z-wall.z1)*dz)/len,openingWidth=Math.min(kind==='door'?.9:1.2,len);if(!len)return;const opening:FloorOpening={id:id(),kind,wallId:wall.id,offset:Math.max(0,Math.min(len-openingWidth,position-openingWidth/2)),width:openingWidth,sillHeight:kind==='door'?0:.9,height:kind==='door'?2.1:1.2};change({...draft,openings:[...openings,opening]});setSelected(opening.id);setMode('select')}
 function wallPointerDown(e:React.PointerEvent,wall:WallSegment){if(mode==='space'){e.stopPropagation();addSpacePoint(svgPoint(e));return}if(mode==='pan'||spacePressed.current||e.button===1){e.stopPropagation();startPan(e);return}e.stopPropagation();if(mode==='wall'){addWall(svgPoint(e));return}if(mode==='door'||mode==='window'){addOpening(e,wall,mode);return}if(mode!=='select')return;setSelected(wall.id);setSelectedRoom(null);const point=svgPoint(e);drag.current={kind:'wall',origin:point,wallId:wall.id,base:structuredClone(draftRef.current)};(e.currentTarget as SVGElement).setPointerCapture(e.pointerId)}
 function deleteSpaceVertex(spaceId:string,index:number){const space=draftRef.current.spaces?.find(item=>item.id===spaceId);if(!space||space.polygon.length<=3)return;change({...draftRef.current,spaces:draftRef.current.spaces?.map(item=>item.id===spaceId?{...item,polygon:item.polygon.filter((_,pointIndex)=>pointIndex!==index)}:item),topology:null});setSelectedVertex(null)}
 function deleteSelectedSpace(){if(!activeSpace||spaces.length<=1)return;change({...draftRef.current,spaces:draftRef.current.spaces?.filter(space=>space.id!==activeSpace.id),topology:null});setSelectedRoom(null);setSelectedVertex(null)}
 function deleteRoomVertex(index:number){const polygon=draftRef.current.polygon;if(!polygon||polygon.length<=3)return;change({...draftRef.current,polygon:polygon.filter((_,pointIndex)=>pointIndex!==index),topology:null});setSelectedVertex(null)}
 function addRoomVertex(){const polygon=draftRef.current.polygon;if(!polygon?.length)return;const index=selectedVertex?.target==='room'?selectedVertex.index:polygon.length-1,next=(index+1)%polygon.length,a=polygon[index],b=polygon[next],point=[(a[0]+b[0])/2,(a[1]+b[1])/2];change({...draftRef.current,polygon:polygon.flatMap((value,pointIndex)=>pointIndex===next?[point,value]:[value]),topology:null});setSelectedVertex({target:'room',index:next===0?0:index+1})}
 function addSpaceVertex(){if(!activeSpace)return;const index=selectedVertex?.target==='space'&&selectedVertex.spaceId===activeSpace.id?selectedVertex.index:activeSpace.polygon.length-1;const next=(index+1)%activeSpace.polygon.length,a=activeSpace.polygon[index],b=activeSpace.polygon[next],point=[(a[0]+b[0])/2,(a[1]+b[1])/2];change({...draftRef.current,spaces:draftRef.current.spaces?.map(item=>item.id===activeSpace.id?{...item,polygon:item.polygon.flatMap((value,pointIndex)=>pointIndex===next?[point,value]:[value])}:item),topology:null});setSelectedVertex({target:'space',spaceId:activeSpace.id,index:next===0?0:index+1})}
 function polygonNodePointerDown(e:React.PointerEvent,target:'space'|'room',index:number,spaceId?:string){if(mode==='pan'||spacePressed.current||e.button===1){e.stopPropagation();startPan(e);return}if(mode!=='select')return;e.stopPropagation();setSelected(null);setSelectedRoom(target==='space'?spaceId||null:'__room__');setSelectedVertex({target,spaceId,index});const point=svgPoint(e);drag.current={kind:target==='space'?'space-node':'room-node',origin:point,spaceId,index,base:structuredClone(draftRef.current)};(e.currentTarget as SVGElement).setPointerCapture(e.pointerId)}
 function nodePointerDown(e:React.PointerEvent,wall:WallSegment,point:Point){if(mode==='pan'||spacePressed.current||e.button===1){e.stopPropagation();startPan(e);return}if(mode!=='select')return;e.stopPropagation();setSelected(wall.id);setSelectedRoom(null);const horizontal=Math.abs(wall.x2-wall.x1)>=Math.abs(wall.z2-wall.z1);drag.current={kind:'node',origin:svgPoint(e),node:point,axis:horizontal?'x':'z',base:structuredClone(draftRef.current)};(e.currentTarget as SVGElement).setPointerCapture(e.pointerId)}
 function openingPointerDown(e:React.PointerEvent,opening:FloorOpening){if(mode==='space'){e.stopPropagation();addSpacePoint(svgPoint(e));return}if(mode==='pan'||spacePressed.current||e.button===1){e.stopPropagation();startPan(e);return}e.stopPropagation();if(mode!=='select')return;const wall=walls.find(item=>item.id===opening.wallId);if(!wall)return;setSelected(opening.id);setSelectedRoom(null);const point=svgPoint(e),dx=wall.x2-wall.x1,dz=wall.z2-wall.z1,len=Math.hypot(dx,dz),position=((point.x-wall.x1)*dx+(point.z-wall.z1)*dz)/len;drag.current={kind:'opening',origin:point,wallId:wall.id,openingId:opening.id,offset:position-opening.offset,base:structuredClone(draftRef.current)};(e.currentTarget as SVGElement).setPointerCapture(e.pointerId)}

 function canvasPointerDown(e:React.PointerEvent<SVGSVGElement>){if(e.button===1||mode==='pan'||spacePressed.current){startPan(e);return}if(mode==='wall'){addWall(svgPoint(e));return}if(mode==='space'){e.stopPropagation();addSpacePoint(svgPoint(e));return}setSelected(null);setSelectedRoom(null);setSelectedVertex(null)}
 function pointerMove(e:React.PointerEvent){
  const operation=drag.current;if(!operation)return;
  if(operation.kind==='pan'){
   const rect=svg.current!.getBoundingClientRect(),sx=viewport.width/rect.width,sz=viewport.height/rect.height,dx=(e.clientX-operation.origin.x)*sx,dz=(e.clientY-operation.origin.z)*sz;
   setViewport({...operation.viewport,x:operation.viewport.x-dx,y:operation.viewport.y-dz});return;
  }
  const p=svgPoint(e),dx=p.x-operation.origin.x,dz=p.z-operation.origin.z,base=operation.base;
  if(operation.kind==='space-node'){const space=base.spaces?.find(item=>item.id===operation.spaceId);if(!space||!space.polygon[operation.index])return;const point=space.polygon[operation.index];const next=snapPoint({x:point[0]+dx,z:point[1]+dz},base),nextPoint=[next.x,next.z];setWorking({...base,spaces:base.spaces?.map(item=>item.id===space.id?{...item,polygon:item.polygon.map((value,index)=>index===operation.index?nextPoint:value)}:item)});return}
  if(operation.kind==='room-node'){const polygon=base.polygon;if(!polygon?.[operation.index])return;const point=polygon[operation.index];const next=snapPoint({x:point[0]+dx,z:point[1]+dz},base),nextPoint=[next.x,next.z];setWorking({...base,polygon:polygon.map((value,index)=>index===operation.index?nextPoint:value)});return}
  if(operation.kind==='node'){const delta=operation.axis==='x'?dx:dz;setWorking(Math.abs(delta)>1e-5?moveNode(base,operation.node,operation.axis,delta):base);return}
  if(operation.kind==='opening'){
   const wall=base.wallSegments?.find(item=>item.id===operation.wallId),opening=base.openings?.find(item=>item.id===operation.openingId);if(!wall||!opening)return;
   const wx=wall.x2-wall.x1,wz=wall.z2-wall.z1,len=Math.hypot(wx,wz),position=((p.x-wall.x1)*wx+(p.z-wall.z1)*wz)/len,offset=Math.max(0,Math.min(len-opening.width,position-(operation.offset||0)));
   setWorking({...base,openings:base.openings?.map(item=>item.id===opening.id?{...item,offset}:item)});return;
  }
  if(operation.kind!=='wall'&&operation.kind!=='opening')return;
  const selectedWall=base.wallSegments?.find(item=>item.id===operation.wallId);if(!selectedWall)return;
  const horizontal=Math.abs(selectedWall.x2-selectedWall.x1)>=Math.abs(selectedWall.z2-selectedWall.z1),delta=horizontal?dz:dx,key=horizontal?'z':'x';
  if(Math.abs(delta)<1e-5)return;
  const parallelIds=new Set([selectedWall.id]),anchors=endpoints(selectedWall);let changed=true;
  while(changed){changed=false;for(const candidate of base.wallSegments||[]){if(parallelIds.has(candidate.id))continue;const isHorizontal=Math.abs(candidate.x2-candidate.x1)>=Math.abs(candidate.z2-candidate.z1);if(isHorizontal!==horizontal)continue;const points=endpoints(candidate);if(points.some(point=>anchors.some(anchor=>distance(point,anchor)<.1))){parallelIds.add(candidate.id);anchors.push(...points);changed=true}}}
  setWorking({...base,wallSegments:(base.wallSegments||[]).map(w=>{
   const values:Partial<WallSegment>={};
   if(parallelIds.has(w.id)){if(horizontal){values.z1=w.z1+delta;values.z2=w.z2+delta}else{values.x1=w.x1+delta;values.x2=w.x2+delta}}
   else {if(anchors.some(point=>distance({x:w.x1,z:w.z1},point)<.1))values[key==='x'?'x1':'z1']=w[key==='x'?'x1':'z1']+delta;if(anchors.some(point=>distance({x:w.x2,z:w.z2},point)<.1))values[key==='x'?'x2':'z2']=w[key==='x'?'x2':'z2']+delta}
   return {...w,...values};
  })});
 }
 function pointerUp(){const operation=drag.current;if(operation&&operation.kind!=='pan'&&JSON.stringify(operation.base)!==JSON.stringify(draftRef.current)){const entries=history.current.slice(0,historyIndex.current+1);entries.push(structuredClone(draftRef.current));history.current=entries;historyIndex.current=entries.length-1;setHistoryVersion(v=>v+1)}drag.current=null}
 function selectedDelete(){
  if(selectedVertex){if(selectedVertex.target==='space'&&selectedVertex.spaceId)deleteSpaceVertex(selectedVertex.spaceId,selectedVertex.index);else if(selectedVertex.target==='room')deleteRoomVertex(selectedVertex.index);return}
  if(!selected){if(selectedRoom&&selectedRoom!=='__room__'&&(draftRef.current.spaces?.length||0)>1)deleteSelectedSpace();return}
  change({...draftRef.current,wallSegments:(draftRef.current.wallSegments||[]).filter(w=>w.id!==selected),openings:(draftRef.current.openings||[]).filter(o=>o.id!==selected&&o.wallId!==selected)});setSelected(null)
 }
 function changeOpening(values:Partial<FloorOpening>){change({...draftRef.current,openings:(draftRef.current.openings||[]).map(o=>o.id===selected?{...o,...values}:o)})}
 function changeWall(values:Partial<WallSegment>){change({...draftRef.current,wallSegments:(draftRef.current.wallSegments||[]).map(w=>w.id===selected?{...w,...values}:w)})}
 function renameSpace(name:string){if(!activeSpace)return;change({...draftRef.current,spaces:(draftRef.current.spaces||[]).map(space=>space.id===activeSpace.id?{...space,name}:space)})}
 function onWheel(e:React.WheelEvent<SVGSVGElement>){e.preventDefault();zoomAt(svgPoint(e),e.deltaY<0?.88:1.14)}
 function save(){setSaving(true);setSaveError('');Promise.resolve(onSave(draftRef.current)).then(result=>{if(result!==false)onClose()}).catch(error=>setSaveError(error instanceof Error?error.message:String(error))).finally(()=>setSaving(false))}
 useEffect(()=>{const down=(e:KeyboardEvent)=>{const target=e.target;if(target instanceof HTMLInputElement||target instanceof HTMLTextAreaElement||target instanceof HTMLSelectElement)return;if(e.code==='Space'&&!e.repeat){spacePressed.current=true;e.preventDefault()}if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'){e.preventDefault();e.shiftKey?redo():undo()}else if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='y'){e.preventDefault();redo()}else if(e.key==='Delete'||e.key==='Backspace'){e.preventDefault();selectedDelete()}else if(e.key==='Escape'){if(start)setStart(null);else onClose()}};const up=(e:KeyboardEvent)=>{if(e.code==='Space')spacePressed.current=false};window.addEventListener('keydown',down);window.addEventListener('keyup',up);return()=>{window.removeEventListener('keydown',down);window.removeEventListener('keyup',up)}},[start,selected,selectedRoom,selectedVertex,historyVersion]);
 useEffect(()=>{const element=canvasFrame.current;if(!element)return;const update=()=>setCanvasSize({width:Math.max(0,element.clientWidth-30),height:Math.max(0,element.clientHeight-24)});update();const observer=new ResizeObserver(update);observer.observe(element);return()=>observer.disconnect()},[]);
 useEffect(()=>{if(canvasSize.width>0&&canvasSize.height>0&&!didInitialFit.current){didInitialFit.current=true;setViewport(fitViewport(draftRef.current,canvasSize.width/canvasSize.height))}},[canvasSize.width,canvasSize.height]);
 const canUndo=historyIndex.current>0,canRedo=historyIndex.current<history.current.length-1;

 return <div className="floorplan-workspace"><header className="floorplan-header"><div><strong>校对户型</strong><span>{spaces.length} 个空间 · {walls.length} 段墙体</span></div><div className="floorplan-header-actions"><button className="icon-btn" aria-label="关闭" onClick={onClose}><X size={18}/></button></div></header>
  {!draft.measurements?.width&&!draft.measurements?.depth&&<p className="floorplan-scale-note" role="status">图纸未识别到尺寸，当前为比例示意。请先设置实测宽度或进深。</p>}
  <nav className="floorplan-toolbar" role="group" aria-label="户型工具">{([['select','选择',MousePointer2],['space','房间',Shapes],['wall','墙体',Plus],['door','门',DoorOpen],['window','窗',RectangleHorizontal],['pan','平移',Hand]] as const).map(([value,label,Icon])=><button className="btn" aria-pressed={mode===value} title={value==='space'?'点击多个点绘制房间轮廓':value==='wall'?'点击两点绘制横向或竖向墙体':value==='select'?'拖动端点可沿墙体原方向伸缩；拖动墙体可平移并保持正交':undefined} key={value} onClick={()=>{setMode(value);setStart(null);setDrawingPoints(value==='space'?drawingPoints:[])}}><Icon size={16}/>{label}</button>)}<button className="btn snap-toggle" aria-pressed={snapToGrid} title="绘制和拖动顶点时按 0.1 m 吸附" onClick={()=>setSnapToGrid(value=>!value)}>{snapToGrid?'网格 0.1m':'自由绘制'}</button>{mode==='space'&&<button className="btn primary" disabled={drawingPoints.length<3} onClick={finishSpace}>完成房间轮廓</button>}<span className="floorplan-tool-divider"/><button className="btn" aria-label="撤销" title="撤销 (Ctrl+Z)" disabled={!canUndo} onClick={undo}><Undo2 size={16}/></button><button className="btn" aria-label="重做" title="重做 (Ctrl+Shift+Z)" disabled={!canRedo} onClick={redo}><Redo2 size={16}/></button><span className="floorplan-tool-divider"/><button className="btn" aria-label="缩小" onClick={()=>zoomAt({x:viewport.x+viewport.width/2,z:viewport.y+viewport.height/2},1.2)}><ZoomOut size={16}/></button><button className="btn" onClick={fit}>适应画布</button><button className="btn" aria-label="放大" onClick={()=>zoomAt({x:viewport.x+viewport.width/2,z:viewport.y+viewport.height/2},.83)}><ZoomIn size={16}/></button></nav>
  <div className="floorplan-canvas-layout"><section className="floorplan-canvas-panel"><div className="floorplan-canvas-frame" ref={canvasFrame}>
    <div className="floorplan-ruler-corner">m</div>
    <svg className="floorplan-ruler-top" viewBox={`0 0 ${canvasSize.width} 24`} preserveAspectRatio="none" aria-hidden="true">
      {gridTicks(viewportLeft,viewportRight).map(value=>{const x=(value-viewportLeft)/(viewportRight-viewportLeft)*canvasSize.width;return <g key={`ruler-x-${value}`}><line className={isMajorTick(value)?'floorplan-ruler-major':'floorplan-ruler-minor'} x1={x} y1={isMajorTick(value)?11:16} x2={x} y2="24"/><text x={x} y="10" textAnchor="middle" fontSize="10">{isMajorTick(value)?value.toFixed(0):''}</text></g>})}
    </svg>
    <svg className="floorplan-ruler-left" viewBox={`0 0 30 ${canvasSize.height}`} preserveAspectRatio="none" aria-hidden="true">
      {gridTicks(viewportTop,viewportBottom).map(value=>{const y=(value-viewportTop)/(viewportBottom-viewportTop)*canvasSize.height;return <g key={`ruler-z-${value}`}><line className={isMajorTick(value)?'floorplan-ruler-major':'floorplan-ruler-minor'} x1={isMajorTick(value)?13:20} y1={y} x2="30" y2={y}/><text x="12" y={y} textAnchor="middle" dominantBaseline="middle" fontSize="10">{isMajorTick(value)?value.toFixed(0):''}</text></g>})}
    </svg>
    <svg ref={svg} className={`floorplan-canvas mode-${mode}`} viewBox={`${viewport.x-pad} ${viewport.y-pad} ${viewport.width+pad*2} ${viewport.height+pad*2}`} onPointerDown={canvasPointerDown} onPointerMove={pointerMove} onPointerUp={pointerUp} onPointerCancel={pointerUp} onWheel={onWheel} aria-label="户型矢量画布；房间轮廓和墙体仅使用横向、竖向线段；拖动端点沿墙体原方向伸缩，拖动墙体可平移并保持正交">
    <g className="floorplan-grid" pointerEvents="none">
      {gridTicks(viewportLeft,viewportRight).map(value=><line key={`grid-x-${value}`} className={isMajorTick(value)?'floorplan-grid-major':'floorplan-grid-minor'} x1={value} y1={viewportTop} x2={value} y2={viewportBottom}/>)}
      {gridTicks(viewportTop,viewportBottom).map(value=><line key={`grid-z-${value}`} className={isMajorTick(value)?'floorplan-grid-major':'floorplan-grid-minor'} x1={viewportLeft} y1={value} x2={viewportRight} y2={value}/>)}
    </g>
    {draft.referenceImageUrl&&<image href={draft.referenceImageUrl} x={imageBounds?.x??0} y={imageBounds?.y??0} width={imageBounds?.width??draft.width} height={imageBounds?.height??draft.depth} opacity={showBackground?backgroundOpacity:0} preserveAspectRatio={imageBounds?"none":"xMidYMid meet"} pointerEvents="none"/>}
    {draft.polygon?.length&&!spaces.length&&<g onPointerDown={e=>{if(mode==='space')return;if(mode==='select'){e.stopPropagation();setSelectedRoom('__room__');setSelected(null);setSelectedVertex(null)}}} className={mode==='select'?'floorplan-space-selectable':''}><polygon points={draft.polygon.map(p=>p.join(',')).join(' ')} fill={selectedRoom==='__room__'?'#aed2bd':'#e7eee8'} fillOpacity={selectedRoom==='__room__'?.72:.44} stroke={selectedRoom==='__room__'?'#56836b':'#9caea4'} strokeWidth={stroke*.55}/><text className="floorplan-space-label" fontSize={labelSize} x={draft.polygon.reduce((sum,p)=>sum+p[0],0)/draft.polygon.length} y={draft.polygon.reduce((sum,p)=>sum+p[1],0)/draft.polygon.length}>房间轮廓</text></g>}
    {spaces.map(space=><g key={space.id} onPointerDown={e=>{if(mode==='space')return;if(mode==='pan'||spacePressed.current||e.button===1){e.stopPropagation();startPan(e);return}e.stopPropagation();if(mode==='select'){setSelectedRoom(space.id);setSelected(null);setSelectedVertex(null)}}} className={mode==='select'?'floorplan-space-selectable':''}><polygon points={space.polygon.map(p=>p.join(',')).join(' ')} fill={space.id===selectedRoom?'#aed2bd':'#e7eee8'} fillOpacity={space.id===selectedRoom?.72:.44} stroke={space.id===selectedRoom?'#56836b':'#9caea4'} strokeWidth={stroke*.55}/><text className="floorplan-space-label" fontSize={labelSize} x={space.polygon.reduce((sum,p)=>sum+p[0],0)/space.polygon.length} y={space.polygon.reduce((sum,p)=>sum+p[1],0)/space.polygon.length}>{space.name}</text></g>)}
    {walls.map(w=><g key={w.id}><line className="floorplan-wall-hit" x1={w.x1} y1={w.z1} x2={w.x2} y2={w.z2} stroke="transparent" strokeWidth={Math.max(w.thickness,stroke)*3} onPointerDown={e=>wallPointerDown(e,w)}/><line className="floorplan-wall" x1={w.x1} y1={w.z1} x2={w.x2} y2={w.z2} stroke={selected===w.id?'#d57848':'#35443e'} strokeWidth={w.thickness} onPointerDown={e=>wallPointerDown(e,w)}/></g>)}
    {openings.map(o=>{const w=walls.find(w=>w.id===o.wallId);if(!w)return null;const dx=w.x2-w.x1,dz=w.z2-w.z1,len=Math.hypot(dx,dz);if(!len)return null;const x=w.x1+dx*(o.offset+o.width/2)/len,z=w.z1+dz*(o.offset+o.width/2)/len;return <g key={o.id}><line className="floorplan-opening-hit" x1={x-dx*o.width/(2*len)} y1={z-dz*o.width/(2*len)} x2={x+dx*o.width/(2*len)} y2={z+dz*o.width/(2*len)} stroke="transparent" strokeWidth={Math.max(w.thickness,stroke)*2.8} onPointerDown={e=>openingPointerDown(e,o)}/><line className={`floorplan-opening ${o.kind}`} x1={x-dx*o.width/(2*len)} y1={z-dz*o.width/(2*len)} x2={x+dx*o.width/(2*len)} y2={z+dz*o.width/(2*len)} stroke={selected===o.id?'#dd713c':o.kind==='door'?'#fcfbf7':'#58a8ba'} strokeWidth={w.thickness} onPointerDown={e=>openingPointerDown(e,o)}/></g>})}
    {mode==='select'&&selectedWall&&endpoints(selectedWall).map((point,index)=>{const horizontal=Math.abs(selectedWall.x2-selectedWall.x1)>=Math.abs(selectedWall.z2-selectedWall.z1);return <circle key={`${selectedWall.id}-${index}`} className={`floorplan-node ${horizontal?'horizontal':'vertical'}`} cx={point.x} cy={point.z} r={Math.max(.075,stroke*.72)} aria-label={horizontal?'沿水平方向伸缩墙体端点':'沿竖直方向伸缩墙体端点'} onPointerDown={e=>nodePointerDown(e,selectedWall,point)}/>})}
    {mode==='select'&&activeSpace&&activeSpace.polygon.map((point,index)=><circle key={`${activeSpace.id}-vertex-${index}`} className={`floorplan-space-node${selectedVertex?.target==='space'&&selectedVertex.spaceId===activeSpace.id&&selectedVertex.index===index?' selected':''}`} cx={point[0]} cy={point[1]} r={Math.max(.09,stroke*.9)} aria-label={`编辑${activeSpace.name}第${index+1}个顶点`} onPointerDown={e=>polygonNodePointerDown(e,'space',index,activeSpace.id)} onDoubleClick={e=>{e.preventDefault();e.stopPropagation();deleteSpaceVertex(activeSpace.id,index)}}/>)}
    {mode==='select'&&selectedRoom==='__room__'&&draft.polygon?.map((point,index)=><circle key={`room-vertex-${index}`} className="floorplan-space-node" cx={point[0]} cy={point[1]} r={Math.max(.09,stroke*.9)} aria-label={`编辑房间第${index+1}个顶点`} onPointerDown={e=>polygonNodePointerDown(e,'room',index)} onDoubleClick={e=>{e.preventDefault();e.stopPropagation();deleteRoomVertex(index)}}/>)}
    {drawingPoints.length>0&&<polyline className="floorplan-drawing-line" points={drawingPoints.map(point=>`${point.x},${point.z}`).join(' ')} fill="none"/>}
    {drawingPoints.map((point,index)=><circle key={`drawing-${index}`} className="floorplan-drawing-node" cx={point.x} cy={point.z} r={Math.max(.08,stroke*.8)}/>)}
    {start&&<circle cx={start.x} cy={start.z} r={stroke} fill="#d86c3c"/>}
   </svg><div className="floorplan-scale-bar" aria-label={`比例尺 ${scaleLength} 米`}><span className="floorplan-scale-line" style={{width:scaleBarWidth}}/><span>{scaleLength} m</span></div></div><footer className="floorplan-canvas-status"><span>{viewport.width.toFixed(1)} × {viewport.height.toFixed(1)} m</span></footer></section>
   <aside className="floorplan-inspector">{draft.measurements&&<section className="floorplan-inspector-section floorplan-measurements"><strong>识别尺寸</strong><span>宽度：{draft.measurements.width??'未识别'} m</span><span>进深：{draft.measurements.depth??'未识别'} m</span><span>墙厚估算：{draft.measurements.wallThickness??'未估出'} m</span></section>}{draft.referenceImageUrl&&<section className="floorplan-reference"><div className="floorplan-inspector-title"><strong>原户型图</strong><button className="btn quiet" aria-pressed={showBackground} onClick={()=>setShowBackground(v=>!v)}>{showBackground?'隐藏原图':'显示原图'}</button></div>{showBackground&&<><img src={draft.referenceImageUrl} alt="上传的户型图"/><label>对照透明度<input aria-label="原图显示强度" type="range" min="0.2" max="1" step=".05" value={backgroundOpacity} onChange={e=>setBackgroundOpacity(Number(e.target.value))}/></label></>}</section>}
    {activeSpace&&<section className="floorplan-inspector-section"><strong>空间信息</strong><label className="field">房间名称<input value={activeSpace.name} onChange={e=>renameSpace(e.target.value)}/></label><label className="field">房间类型<input value={activeSpace.type||''} placeholder="例如：客厅、卧室、厨房" onChange={e=>change({...draftRef.current,spaces:draftRef.current.spaces?.map(space=>space.id===activeSpace.id?{...space,type:e.target.value||null}:space),topology:null})}/></label><span className="floorplan-editor-hint">拖动轮廓上的圆点编辑房间顶点，双击顶点可删除</span><button className="btn" onClick={addSpaceVertex}>添加顶点</button>{selectedVertex?.target==='space'&&selectedVertex.spaceId===activeSpace.id&&<button className="btn danger" disabled={activeSpace.polygon.length<=3} onClick={()=>deleteSpaceVertex(activeSpace.id,selectedVertex.index)}><Trash2 size={15}/>删除当前顶点</button>}<button className="btn danger" disabled={spaces.length<=1} onClick={deleteSelectedSpace}><Trash2 size={15}/>删除房间</button></section>}
    {selectedRoom==='__room__'&&draft.polygon?.length&&!activeSpace&&<section className="floorplan-inspector-section"><strong>房间轮廓</strong><span className="floorplan-editor-hint">拖动轮廓上的圆点编辑房间顶点</span><button className="btn" onClick={addRoomVertex}>添加顶点</button>{selectedVertex?.target==='room'&&<button className="btn danger" disabled={draft.polygon.length<=3} onClick={()=>deleteRoomVertex(selectedVertex.index)}><Trash2 size={15}/>删除当前顶点</button>}</section>}
    {selectedOpening&&<section className="floorplan-inspector-section"><strong>{selectedOpening.kind==='door'?'门洞参数':'窗户参数'}</strong><label className="field">距墙起点 / m<input type="number" min="0" step=".05" value={selectedOpening.offset} onChange={e=>changeOpening({offset:Math.max(0,Number(e.target.value))})}/></label><label className="field">宽度 / m<input type="number" min=".05" step=".05" value={selectedOpening.width} onChange={e=>changeOpening({width:Math.max(.05,Number(e.target.value))})}/></label><label className="field">底部高度 / m<input type="number" min="0" step=".05" value={selectedOpening.sillHeight} onChange={e=>changeOpening({sillHeight:Math.max(0,Number(e.target.value))})}/></label><label className="field">洞口高度 / m<input type="number" min=".05" step=".05" value={selectedOpening.height} onChange={e=>changeOpening({height:Math.max(.05,Number(e.target.value))})}/></label></section>}
    {selectedWall&&<section className="floorplan-inspector-section"><strong>墙体参数</strong>{([['thickness','墙厚']] as const).map(([key,label])=><label className="field" key={key}>{label} / m<input type="number" min=".04" max="1" step=".01" value={selectedWall[key]} onChange={e=>changeWall({[key]:Number(e.target.value)})}/></label>)}<button className="btn danger" onClick={selectedDelete}><Trash2 size={15}/>删除所选</button></section>}
    <section className="floorplan-inspector-section floorplan-dimensions"><strong>户型尺寸</strong>
     <div className="floorplan-dimension-row"><span className="floorplan-dimension-label">宽 / m</span><input type="number" min="1" max="100" step=".01" value={width} onChange={e=>setWidth(e.target.value)}/><button className="btn" onClick={()=>{const n=Number(width);if(n>.5&&n<=100){const next=resizeRoom(draftRef.current,{width:n,depth:draftRef.current.depth*n/draftRef.current.width,height:draftRef.current.height});change(next);setViewport(fitViewport(next,canvasSize.width&&canvasSize.height?canvasSize.width/canvasSize.height:1.55))}}}>应用</button></div>
     <div className="floorplan-dimension-row"><span className="floorplan-dimension-label">进深 / m</span><input type="number" min="1" max="100" step=".01" value={depth} onChange={e=>setDepth(e.target.value)}/><button className="btn" onClick={()=>{const n=Number(depth);if(n>.5&&n<=100){const next=resizeRoom(draftRef.current,{width:draftRef.current.width,depth:n,height:draftRef.current.height});change(next);setViewport(fitViewport(next,canvasSize.width&&canvasSize.height?canvasSize.width/canvasSize.height:1.55))}}}>应用</button></div>
     <div className="floorplan-dimension-row"><span className="floorplan-dimension-label">层高 / m</span><input type="number" min="1.5" max="10" step=".01" value={height} onChange={e=>setHeight(e.target.value)}/><button className="btn" onClick={()=>{const n=Number(height);if(n>1.5&&n<=10)change({...draftRef.current,height:n,wallSegments:walls.map(w=>({...w,height:n}))})}}>应用</button></div>
     <div className="floorplan-dimension-row"><span className="floorplan-dimension-label">墙厚 / m</span><input type="number" min=".04" max="1" step=".01" value={thickness} onChange={e=>setThickness(e.target.value)}/><button className="btn" onClick={()=>{const n=Number(thickness);if(n>.03&&n<=1)change({...draftRef.current,wallSegments:walls.map(w=>({...w,thickness:n}))})}}>应用</button></div>
    </section>
   </aside></div>
  {saveError&&<p className="floorplan-save-error" role="alert">应用失败：{saveError}</p>}
  <div className="floorplan-footer"><div><button className="btn" disabled={saving} onClick={onClose}>取消</button><button className="btn primary" disabled={saving} onClick={save}>{saving?'正在应用':'应用修改'}</button></div></div>
 </div>
}
