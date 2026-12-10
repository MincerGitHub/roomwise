import type {FunctionalProfile,Item} from './types';

type Props={item:Item;disabled?:boolean;onChange:(profile:FunctionalProfile)=>void};

export default function FunctionalProfileFields({item,disabled=false,onChange}:Props){
 const profile=item.functionalProfile??item.furnitureSnapshot?.functionalProfile??{};
 const fields:{key:keyof FunctionalProfile;label:string;maximum:number}[]=[];
 if(['desk','table','dressing_table'].includes(item.category))fields.push({key:'surfaceHeight',label:'台面高度',maximum:10});
 if(['chair','armchair','stool','dressing_chair'].includes(item.category))fields.push({key:'seatHeight',label:'座面高度',maximum:10},{key:'rearUseDepth',label:'椅后撤深度',maximum:5});
 if(['double_bed','single_bed','kids_bed'].includes(item.category))fields.push({key:'bedsideAccess',label:'床侧使用宽度',maximum:5});
 if(['wardrobe','cabinet','bookshelf','shelf','children_cabinet','tv_stand','sofa'].includes(item.category))fields.push({key:'frontUseDepth',label:'正面使用深度',maximum:5});
 if(!fields.length)return null;
 return <details className="functional-profile-fields">
  <summary>使用空间要求（可选）</summary>
  <p className="hint">填写的尺寸会作为必须满足的布局要求；留空保留默认建议。请按实际家具和需要填写，不会自动套用实验尺寸。</p>
  {item.category.includes('bed')&&<p className="hint">床侧宽度要求左右至少一侧留空，检查靠床尾最长 1.2 米的区域。</p>}
  <div className="field-grid">{fields.map(({key,label,maximum})=><label className="field" key={key}>{label} / m<input aria-label={label} type="number" min="0.01" max={maximum} step="0.01" disabled={disabled} value={typeof profile[key]==='number'?profile[key]:''} onChange={event=>{
   const value=event.target.value;
   if(value==='')onChange({...profile,[key]:null});
   else if(Number.isFinite(Number(value))&&Number(value)>0&&Number(value)<=maximum)onChange({...profile,[key]:Number(value)});
  }}/></label>)}</div>
  <label className="field">使用空间来源说明<input aria-label="使用空间来源说明" value={profile.note||''} maxLength={500} disabled={disabled} onChange={event=>onChange({...profile,note:event.target.value})}/></label>
 </details>;
}
