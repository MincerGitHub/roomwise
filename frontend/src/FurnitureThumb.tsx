import {useEffect,useState} from 'react';
import {Box,LoaderCircle,ImageOff} from 'lucide-react';
import {furnitureThumbnail,thumbnailKey} from './furnitureThumbnail';
import type {Item} from './types';
import './furnitureThumbnail.css';

type Thumbnail={key:string;src:string;state:'ready'|'error'};

export default function FurnitureThumb({item}:{item:Item}){
 const [thumbnail,setThumbnail]=useState<Thumbnail|null>(null);
 const [failedPhoto,setFailedPhoto]=useState('');
 const photo=!item.assetUrl&&item.photoUrl&&item.photoUrl!==failedPhoto?item.photoUrl:'';
 const key=thumbnailKey(item);
 useEffect(()=>{
  if(photo)return;
  let cancelled=false;
  furnitureThumbnail(item).then(src=>{if(!cancelled)setThumbnail({key,src,state:'ready'});})
   .catch(()=>{if(!cancelled)setThumbnail({key,src:'',state:'error'});});
  return()=>{cancelled=true;};
 },[key,photo]);
 const current=thumbnail?.key===key?thumbnail:null;
 const source=item.assetUrl?'model':photo?'photo':'template';
 if(photo||current?.state==='ready')return <img src={photo||current!.src} alt="" data-thumbnail-source={source}
  data-thumbnail-state="ready" data-model-url={item.assetUrl||undefined} onError={()=>{if(photo)setFailedPhoto(photo);}}/>;
 const failed=current?.state==='error';
 const title=failed?'家具缩略图暂不可用':item.assetUrl?'正在加载家具模型缩略图':'正在准备家具缩略图';
 return <span className={`furniture-thumb-placeholder ${failed?'is-error':'is-loading'}`} aria-hidden="true" title={title}
  data-thumbnail-source={source} data-thumbnail-state={failed?'error':'loading'} data-model-url={item.assetUrl||undefined}>
  {failed?<ImageOff size={20}/>:item.assetUrl?<LoaderCircle size={20}/>:<Box size={20}/>}<small>{failed?'预览暂不可用':'加载中'}</small>
 </span>;
}
