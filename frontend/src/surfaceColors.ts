import type {Room,Scene} from './types';

export const colorKeys=['floorColor','wallColor'] as const;
export const textureKeys=['floorTexture','wallTexture'] as const;
export const finishes={
 oak:{name:'橡木',metres:2.4,normal:.30,median:0xc1a57f},
 parquet:{name:'人字拼',metres:1.7,normal:.46,median:0xa77a53},
 limestone:{name:'石纹砖',metres:2.4,normal:.30,median:0xddd5ca},
 marble:{name:'大理石',metres:2.4,normal:.18,median:0xe8e8e6},
 terrazzo:{name:'水磨石',metres:1.2,normal:.24,median:0xcec7b9},
 plaster:{name:'细灰泥',metres:1,normal:.17,median:0xebe8e0},
 slats:{name:'木格栅',metres:1.2,normal:.75,median:0xba9671},
 subway:{name:'小白砖',metres:1,normal:.56,median:0xefefeb},
};
export type TextureId=keyof typeof finishes;
export const textureOptions={
 floorTexture:['oak','parquet','limestone','marble','terrazzo'],
 wallTexture:['plaster','slats','limestone','marble','subway'],
} as const satisfies Record<typeof textureKeys[number],readonly TextureId[]>;
export type ColorKey=typeof colorKeys[number];
export type TextureKey=typeof textureKeys[number];
// An omitted key preserves each room's current setting. null restores its default.
export type FinishChanges={[K in ColorKey|TextureKey]?:Room[K]|null};

export function colorTargets(scene:Scene,wholeHouse:boolean){
 return wholeHouse&&scene.house?scene.house.rooms.map(r=>r.room):[scene.room];
}

export function withFinishes(scene:Scene,wholeHouse:boolean,changes:FinishChanges):Scene{
 const paint=(room:Room)=>{
  const next={...room};
  function assign<K extends ColorKey|TextureKey>(key:K){
   const value=changes[key];
   if(value===null)delete next[key];
   else if(value!==undefined)next[key]=value;
  }
  for(const key of [...colorKeys,...textureKeys])assign(key);
  return next;
 };
 const house=scene.house;
 return {...scene,room:paint(scene.room),house:wholeHouse&&house?
  {...house,rooms:house.rooms.map(r=>({...r,room:paint(r.room)}))}:house};
}
