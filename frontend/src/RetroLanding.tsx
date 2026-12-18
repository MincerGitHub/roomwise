import { ArrowDown, ArrowUpRight, Armchair, Disc3, Orbit, PanelsTopLeft } from 'lucide-react';
import './retro.css';

function Butterfly({ small = false }: { small?: boolean }) {
  return <svg className={'rw-butterfly' + (small ? ' small' : '')} viewBox="0 0 80 56" aria-hidden="true"><g stroke="#513777" strokeWidth="1.4" fill="url(#wing)">
    <path d="M39 32C25 4 2 -3 4 11c1 12 14 23 25 23C8 29 14 51 25 48c7-2 12-9 15-15Z"/>
    <path d="M41 32C55 4 78 -3 76 11c-1 12-14 23-25 23 21-5 15 17 4 14-7-2-12-9-15-15Z"/>
    </g><path d="m38 29 3 10m-3-12-3-6m5 6 4-7" stroke="#62325e" fill="none"/></svg>;
}

export default function RetroLanding() {
  return <div className="retro-page" id="top">
    <svg width="0" height="0" aria-hidden="true" className="rw-defs"><defs><linearGradient id="wing" x2=".2" y2="1" gradientUnits="objectBoundingBox"><stop stopColor="#faf8ff"/><stop offset=".32" stopColor="#f290cb"/><stop offset=".64" stopColor="#c09af7"/><stop offset="1" stopColor="#8bafed"/></linearGradient></defs></svg>
    <header className="rw-top"><a className="rw-logo" href="#top"><Orbit/> Roomwise</a><span className="rw-edition">归置设计室 / MILLENNIUM EDITION</span><a href="/" className="rw-nav">工作台 <ArrowUpRight size={16}/></a></header>
    <main><section className="rw-hero" aria-labelledby="rw-title">
      <div className="rw-orbit" aria-hidden="true"/><div className="rw-orbit second" aria-hidden="true"/>
      <img className="rw-chair" src="/retro/archive-chair.png" alt="归置家具档案中的酒红色折椅模型"/>
      <Butterfly/><Butterfly small/>
      <span className="rw-star star-a" aria-hidden="true">✦</span><span className="rw-star star-b" aria-hidden="true">✧</span><span className="rw-star star-c" aria-hidden="true">✦</span>
      <div className="rw-copy"><div className="rw-kicker"><Disc3 size={15}/> DIGITAL SPACE CLUB <i/> VOL. 01</div>
      <h1 id="rw-title">Roomwise</h1><p className="rw-tagline">旧家具，新宇宙。</p><p className="rw-description">从一把熟悉的椅子开始，为下一间房重新排布生活。</p>
      <div className="rw-actions"><a href="/" className="rw-launch">进入空间设计室 <ArrowUpRight size={18}/></a><a href="#archive" className="rw-archive-link">浏览档案 <ArrowDown size={15}/></a></div></div>
      <div className="rw-caption">OBJECT 001 <span>/</span> 酒红折椅</div></section>
      <section className="rw-archive" id="archive" aria-labelledby="rw-archive-title"><div className="rw-archive-head"><h2 id="rw-archive-title">空间档案 <span>Space Archive</span></h2><span>INDEX : 01—02</span></div>
      <div className="rw-cards"><a className="rw-card" href="/"><PanelsTopLeft/><div><small>01 / SPACE PLANNER</small><h3>我的房间</h3><p>房间尺寸、家具位置与布局方案</p></div><ArrowUpRight/></a><a className="rw-card" href="/?panel=library"><Armchair/><div><small>02 / OBJECT LIBRARY</small><h3>我的家具库</h3><p>单品照片、尺寸与三维模型</p></div><ArrowUpRight/></a></div></section></main>
    <footer className="rw-footer"><span>ROOMWISE STUDIO</span><span>归置 · 千禧特刊 / 001</span></footer>
  </div>;
}
