import {useEffect,useRef,type CSSProperties} from 'react';
import {Check,Pipette,RotateCcw} from 'lucide-react';
import type {Scene} from './types';
import {colorTargets,colorKeys,finishes,textureKeys,textureOptions,type FinishChanges,type ColorKey,type TextureKey} from './surfaceColors';

const palettes={
 floorColor:[['白蜡木','#e9d8bc'],['浅橡木','#d8b588'],['蜂蜜棕','#bc8855'],['胡桃木','#825942'],['烟灰木','#93867a'],['炭灰','#595653']],
 wallColor:[['暖白','#faf6ec'],['燕麦','#e3d4be'],['雾灰','#c9cdcf'],['鼠尾草绿','#a3b6a1'],['雾霾蓝','#93aebf'],['陶土粉','#d9aa96']],
};
const labels={floorColor:'地板',wallColor:'墙面',floorTexture:'地板',wallTexture:'墙面'};

type Props={
 scene:Scene;
 wholeHouse:boolean;
 mode:'color'|'texture';
 changes:FinishChanges;
 onChange:(changes:FinishChanges)=>void;
 onCancel:()=>void;
 onApply:()=>void;
};

export default function SurfacePalette({scene,wholeHouse,mode,changes,onChange,onCancel,onApply}:Props){
 const panel=useRef<HTMLDivElement>(null);
 const rooms=colorTargets(scene,wholeHouse);
 const scope=wholeHouse?'全屋':scene.house?.rooms.find(room=>room.id===scene.activeRoomId)?.name??'当前房间';
 const changed=(key:ColorKey|TextureKey)=>changes[key]!==undefined&&rooms.some(room=>(room[key]?.toLowerCase()??null)!==changes[key]);
 const colorsChanged=colorKeys.some(changed),texturesChanged=textureKeys.some(changed);
 const title=mode==='texture'?'纹理':'配色';
 const applyLabel=colorsChanged&&texturesChanged?'应用全部更改':texturesChanged?'应用纹理':colorsChanged?'应用配色':'应用'+title;
 useEffect(()=>{panel.current?.scrollTo(0,0);},[mode]);
 useEffect(()=>{
  panel.current?.focus({preventScroll:true});
  const escape=(event:KeyboardEvent)=>{
   if(event.key==='Escape'){event.preventDefault();event.stopPropagation();onCancel();}
  };
  const outside=(event:PointerEvent)=>{
   if(!panel.current?.closest('.room-preview')?.contains(event.target as Node))onCancel();
  };
  document.addEventListener('keydown',escape,true);
  document.addEventListener('pointerdown',outside,true);
  return ()=>{
   document.removeEventListener('keydown',escape,true);
   document.removeEventListener('pointerdown',outside,true);
  };
 },[onCancel]);

 function texturePicker(key:TextureKey){
  const label=labels[key];
  const mixed=changes[key]===undefined&&new Set(rooms.map(room=>room[key]??null)).size>1;
  const value=changes[key]===undefined?rooms[0]?.[key]:changes[key];
  return <div key={key} role="group" aria-label={label+'纹理'}>
   <div className="finish-label">
    <strong>{label}</strong>
    <span>{mixed?'多种纹理':value?finishes[value].name:'默认纹理'}</span>
    <button type="button" aria-label={label+'恢复默认纹理'} disabled={!mixed&&!value} onClick={()=>onChange({...changes,[key]:null})}><RotateCcw size={12}/>默认</button>
   </div>
   <div className="texture-swatches">
    {textureOptions[key].map(id=>{
     const selected=!mixed&&value===id;
     return <button key={id} type="button" aria-pressed={selected} onClick={()=>onChange({...changes,[key]:id})}>
      <img src={'/materials/interior/'+id+'-sample.webp'} alt="" draggable={false}/>
      {selected&&<Check size={14} strokeWidth={3}/>}
      <span>{finishes[id].name}</span>
     </button>;
    })}
   </div>
  </div>;
 }

 function picker(key:ColorKey){
  const label=labels[key],options=palettes[key];
  const saved=new Set(rooms.map(room=>room[key]?.toLowerCase()??null));
  const mixed=changes[key]===undefined&&saved.size>1;
  const value=changes[key]===undefined?rooms[0]?.[key]?.toLowerCase():changes[key];
  const preset=options.find(([,color])=>color===value);
  const custom=!mixed&&!!value&&!preset;
  const choose=(color:string|null)=>onChange({...changes,[key]:color});
  return <div key={key} role="group" aria-label={label+'颜色'}>
   <div className="finish-label">
    <strong>{label}</strong>
    <span>{mixed?'多种颜色':preset?.[0]??value?.toUpperCase()??'原色'}</span>
    <button type="button" aria-label={label+'恢复原色'} disabled={!mixed&&!value} onClick={()=>choose(null)}><RotateCcw size={12}/>原色</button>
   </div>
   <div className="finish-swatches">
    {options.map(([name,color])=>{
     const selected=!mixed&&value===color;
     return <button key={color} type="button" title={name+' · '+color.toUpperCase()} aria-label={name} aria-pressed={selected}
      style={{'--swatch':color} as CSSProperties} onClick={()=>choose(color)}>{selected&&<Check size={16} strokeWidth={3}/>}</button>;
    })}
    <label className="finish-custom" title={'自定义'+label+'颜色'} data-selected={custom} style={{backgroundColor:custom?value:undefined}}>
     <Pipette size={15}/>
     <input type="color" aria-label={'自定义'+label+'颜色'} value={(!mixed&&value)||(key==='floorColor'?'#c1a57f':'#ebe8e0')} onChange={event=>choose(event.currentTarget.value)}/>
    </label>
   </div>
  </div>;
 }
 return <div className="surface-palette" data-mode={mode} ref={panel} role="dialog" tabIndex={-1} aria-label={'地板和墙面'+title}>
  <div className="finish-heading"><strong>空间{title}</strong><span title={scope}>{scope}</span></div>
  {mode==='texture'?textureKeys.map(texturePicker):colorKeys.map(picker)}
  <div className="finish-actions">
   <button type="button" className="btn quiet" onClick={onCancel}>取消</button>
   <button type="button" className="btn primary" onClick={onApply} disabled={!colorsChanged&&!texturesChanged}>{applyLabel}</button>
  </div>
 </div>;
}
