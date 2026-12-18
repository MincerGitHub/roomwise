import {useRef,useState} from 'react';
import {ArrowDownRight, ArrowUpRight, Menu, ScanLine, X} from 'lucide-react';
import {Card,CardHeader,CardTitle,CardDescription} from './components/ui/card';

const works=[
  {name:'居室透视',tag:'INTERIOR',image:'/cyber/room.png'},
  {name:'空间平面',tag:'FLOOR PLAN',image:'/cyber/plan.png'},
  {name:'酒红折椅',tag:'OBJECT',image:'/retro/archive-chair.png'},
] as const;

export default function CyberPortfolio(){
  const menu=useRef<HTMLDialogElement>(null),viewer=useRef<HTMLDialogElement>(null);
  const [index,setIndex]=useState(0),[open,setOpen]=useState(false);
  return <div className="cyber" id="portfolio">
    <header className="cp-nav"><a href="#portfolio"><ScanLine size={21}/>归置 <b>ROOMWISE</b></a><span>DESIGN ARCHIVE / CN</span><button aria-label="打开导航" aria-controls="cyber-nav" aria-expanded={open} onClick={()=>{menu.current?.showModal();setOpen(true)}}><Menu/></button></header>
    <section className="cp-hero" aria-labelledby="cp-title"><div className="cp-cover"/><div className="cp-lines"/><div className="cp-head"><small>SPACE DESIGN ARCHIVE　//　001</small><h1 id="cp-title" data-text="ROOMWISE">ROOMWISE</h1><p>空间设计作品集</p><a href="#studio">进入工作台 <ArrowDownRight size={16}/></a></div></section>
    <section id="works" className="cp-works"><header><h2>SELECTED WORKS <span>精选作品</span></h2><small>INDEX / 03</small></header>
      <div className="cp-grid">{works.map((w,i)=><Card key={w.tag} className="cp-card"><button aria-label={`查看${w.name}`} onClick={()=>{setIndex(i);viewer.current?.showModal()}}><img src={w.image} alt=""/><CardHeader><CardDescription>0{i+1} / {w.tag}</CardDescription><CardTitle>{w.name}</CardTitle><ArrowUpRight size={18}/></CardHeader></button></Card>)}</div></section>
    <dialog ref={menu} id="cyber-nav" aria-label="站点导航" onClose={()=>setOpen(false)} className="cp-menu"><button className="cp-close" aria-label="关闭导航" onClick={()=>menu.current?.close()}><X/></button><small>ROOMWISE / NAVIGATION</small><nav>{[['01','作品集','portfolio'],['02','精选作品','works'],['03','空间工作台','studio']].map(([n,l,id])=><a key={id} href={'#'+id} onClick={()=>menu.current?.close()}><small>{n}</small>{l}<ArrowUpRight/></a>)}</nav></dialog>
    <dialog ref={viewer} className="cp-viewer" aria-label={works[index].name}><button aria-label="关闭作品" className="cp-close" onClick={()=>viewer.current?.close()}><X/></button><img src={works[index].image} alt={works[index].name}/><p>{works[index].name}　/　{works[index].tag}</p></dialog>
  </div>;
}
