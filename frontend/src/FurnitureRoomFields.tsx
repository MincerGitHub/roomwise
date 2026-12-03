import type {Item,Scene} from './types';
import {Info} from 'lucide-react';

export default function FurnitureRoomFields({scene,item,disabled,onMove,onLock}:{
 scene:Scene;item:Item;disabled:boolean;onMove:(roomId:string)=>void;onLock:()=>void;
}){
 if(!scene.house)return null;
 const owner=scene.house.rooms.find(room=>room.items.some(current=>current.id===item.id));
 const hint=item.locked?'位置已锁定，生成时也会留在当前房间。':item.roomLocked?'全屋生成时留在当前房间，仍可调整房间内的摆放。':'全屋生成可调整所属房间；桌椅等关联家具一起安排。';
 return <div className="furniture-room-fields">
  <label className="field">所属房间<select aria-label="家具所属房间" value={owner?.id||scene.activeRoomId||''} disabled={disabled||item.locked} onChange={event=>onMove(event.target.value)}>
   {scene.house.rooms.map(room=><option value={room.id} key={room.id}>{room.name}</option>)}
  </select></label>
  <div className="toggle-row"><span>锁定所属房间<span className="room-assignment-hint" role="img" tabIndex={0} aria-label={hint} title={hint}><Info size={12}/></span></span><button type="button" aria-label="切换所属房间锁定" aria-pressed={!!item.roomLocked} disabled={disabled} className={`toggle ${item.roomLocked?'on':''}`} onClick={onLock}><span/></button></div>
 </div>;
}
