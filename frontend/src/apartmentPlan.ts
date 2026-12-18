/** Hand-traced from the supplied drawing. Metres; drawing top is negative Z.
 * Horizontal dimension chain is authoritative for scale. The lower wall edge
 * extends past the vertical dimension chain, so its depth is an estimate.
 * Coordinates are wall centrelines, not surveyed clear room dimensions.
 */
export type Point = [number, number];
export type PlanRoom = {id:string; name:string; kind:'living'|'bedroom'|'wet'|'outdoor'; polygon:Point[]; label:Point; color:number; description:string};
export type Opening = {kind:'door'|'window'|'sliding'; offset:number; width:number; sill:number; height:number; swing:number};
export type PlanWall = {id:string; a:Point; b:Point; thickness:number; height?:number|null; openings:Opening[]};
export type FloorPlan = {id:string;sourceArea:number;rooms:PlanRoom[];walls:PlanWall[]};
export const planScale = (919-218) / 7.9;
export const tracePoint = (x:number,y:number):Point => [(x-218)/planScale,(y-180)/planScale];
const polygon = (points:Point[]) => points.map(([x,y])=>tracePoint(x,y));
const room = (id:string,name:string,kind:PlanRoom['kind'],points:Point[],label:Point,color:number,description:string):PlanRoom => ({id,name,kind,polygon:polygon(points),label:tracePoint(...label),color,description});
export const apartmentPlan = {
 id:'apartment-76', name:'三房两厅 · 户型模型', reference:'/floorplans/apartment-76.jpg',
 sourceArea:76, defaultHeight:2.7,
 horizontalDimensions:[3.1,.4,2.4,1.2,.8], verticalDimensions:[1.75,2.9,2.3,1.75,1],
 rooms:[
  room('living','客餐厅','living',[[218,180],[366,180],[366,408],[493,408],[493,600],[650,600],[650,697],[493,697],[493,950],[218,950],[218,590],[250,590],[250,485],[198,485],[198,385],[218,385]],[342,735],0xdfcfb8,'入户、餐厅与客厅相连，左侧保留飘窗，南侧通向阳台。'),
  room('kitchen','厨房','wet',[[366,180],[530,180],[530,408],[366,408]],[447,303],0xd6d9d0,'位于入户右侧，外侧为设备平台。'),
  room('utility','设备平台','outdoor',[[530,180],[590,180],[590,335],[530,335]],[560,260],0xc9d0c8,'原图标注 AC；围护高度按示意设置。'),
  room('bathroom','公卫','wet',[[530,335],[650,335],[650,600],[493,600],[493,408],[530,408]],[574,461],0xbfd1cb,'保留北侧湿区、洗手区和通道开口。'),
  room('bedroom-north','次卧 1','bedroom',[[650,335],[900,335],[900,600],[650,600]],[777,466],0xe1c9aa,'图右上方卧室，窗户位于右侧外墙。'),
  room('bedroom-east','次卧 2','bedroom',[[650,600],[900,600],[900,850],[740,850],[740,795],[650,795]],[783,729],0xe4cdb1,'图右侧中部卧室，保留南侧转角和转角窗。'),
  room('master','主卧','bedroom',[[493,697],[650,697],[650,795],[740,795],[740,1090],[493,1090]],[611,929],0xd9bd9d,'保留入口转折，南侧设窗；南端进深按图比例估算。'),
  room('balcony','阳台','outdoor',[[218,950],[493,950],[493,1090],[218,1090]],[351,1022],0xcfd4cb,'与客厅通过移门相连，进深按墙线比例估算。'),
 ] as PlanRoom[],
};
type TraceOpening = [Opening['kind'],number,number,number?,number?,number?];
function wall(id:string,a:Point,b:Point,thickness=.16,openings:TraceOpening[]=[],height?:number):PlanWall {
 const origin = a[0]===b[0]?a[1]:a[0];
 return {id,a:tracePoint(...a),b:tracePoint(...b),thickness,height,openings:openings.map(([kind,start,end,sill=0,h=2.1,swing=1])=>({kind,offset:(start-origin)/planScale,width:(end-start)/planScale,sill,height:h,swing}))};
}
export const apartmentWalls:PlanWall[] = [
 wall('entry-north',[218,180],[530,180],.22,[['door',269,357,0,2.1,1]]),
 wall('platform-north',[530,180],[590,180],.10,[],1.05),
 wall('platform-east',[590,180],[590,335],.10,[],1.05),
 wall('north-step',[530,335],[900,335],.20,[['window',592,640,.95,1.3]]),
 wall('east',[900,335],[900,850],.20,[['window',389,536,.75,1.55],['window',655,840,.55,1.75]]),
 wall('east-bay-south',[740,850],[900,850],.16,[['window',754,892,.55,1.75]]),
 wall('master-east',[740,795],[740,1090],.22),
 wall('south',[218,1090],[740,1090],.20,[['window',230,480,.15,2.15],['window',541,718,.75,1.55]]),
 wall('balcony-west',[218,950],[218,1090],.12,[],1.05),
 wall('living-west',[218,590],[218,950],.22),
 wall('living-recess-south',[218,590],[250,590],.18),
 wall('living-recess',[250,485],[250,590],.18),
 wall('bay-south',[198,485],[250,485],.12,[['window',205,242,.65,1.65]]),
 wall('bay-west',[198,385],[198,485],.12,[['window',393,477,.65,1.65]]),
 wall('bay-north',[198,385],[218,385],.12),
 wall('entry-west',[218,180],[218,385],.20,[['window',223,260,1.0,1.1],['window',282,362,.75,1.55]]),
 wall('kitchen-west',[366,180],[366,408],.12,[['sliding',272,337,0,2.1]]),
 wall('kitchen-south',[366,408],[530,408],.12),
 wall('kitchen-east',[530,180],[530,408],.16,[['window',214,305,.95,1.3]]),
 wall('bathroom-west',[493,408],[493,600],.16),
 wall('bathroom-door',[493,503],[650,503],.10,[['door',575,640,0,2.05,-1]]),
 wall('bedroom-north-west',[650,335],[650,600],.12,[['door',505,580,0,2.1,-1]]),
 wall('bedroom-divider',[650,600],[900,600],.14),
 wall('bedroom-east-west',[650,600],[650,795],.12,[['door',610,685,0,2.1,-1]]),
 wall('master-entry',[493,697],[650,697],.12,[['door',510,585,0,2.1,1]]),
 wall('master-step',[650,795],[740,795],.20),
 wall('master-west',[493,697],[493,1090],.20),
 wall('balcony-entry',[218,950],[493,950],.16,[['sliding',284,476,0,2.3]]),
];
export function polygonArea(points:Point[]) {return Math.abs(points.reduce((sum,a,i)=>{const b=points[(i+1)%points.length];return sum+a[0]*b[1]-b[0]*a[1]},0))/2}
export const apartmentBounds = (()=>{const points=apartmentPlan.rooms.flatMap(r=>r.polygon);return {minX:Math.min(...points.map(p=>p[0])),maxX:Math.max(...points.map(p=>p[0])),minZ:Math.min(...points.map(p=>p[1])),maxZ:Math.max(...points.map(p=>p[1]))}})();
// The editing workspace uses nonnegative coordinates, shared by furniture,
// exported JSON and the backend's boundary / partition checks.
export function createApartmentRoom(){
 const shift=([x,z]:Point):Point=>[x-apartmentBounds.minX,z-apartmentBounds.minZ];
 const floorPlan:FloorPlan={id:apartmentPlan.id,sourceArea:76,
  rooms:apartmentPlan.rooms.map(room=>({...room,polygon:room.polygon.map(shift),label:shift(room.label)})),
  walls:apartmentWalls.map(wall=>({...wall,a:shift(wall.a),b:shift(wall.b),openings:wall.openings.map(o=>({...o}))})),
 };
 const outline:Point[]=[[218,180],[590,180],[590,335],[900,335],[900,850],[740,850],[740,1090],[218,1090],[218,590],[250,590],[250,485],[198,485],[198,385],[218,385]];
 return {width:apartmentBounds.maxX-apartmentBounds.minX,depth:apartmentBounds.maxZ-apartmentBounds.minZ,height:2.7,
  polygon:outline.map(point=>shift(tracePoint(...point))),floorPlan,
  door:{wall:'south' as const,offset:shift(tracePoint(269,180))[0],width:(357-269)/planScale,clearance:1.05},
  windows:[{id:'window-master',wall:'north' as const,offset:shift(tracePoint(541,1090))[0],width:(718-541)/planScale,sillHeight:.75},
   {id:'window-bedroom-north',wall:'east' as const,offset:tracePoint(900,389)[1],width:(536-389)/planScale,sillHeight:.75},
   {id:'window-bedroom-east',wall:'east' as const,offset:tracePoint(900,655)[1],width:(840-655)/planScale,sillHeight:.55}],
 };
}
