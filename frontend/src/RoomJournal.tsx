import {useRef,useState} from 'react';
import {ArrowRight, BookOpen, Flower2, Sparkles, X} from 'lucide-react';
import '@fontsource/cormorant/latin-600.css';
import './journal.css';

const posts=[
 {label:'空间观察',title:'让光线经过客厅',en:'A Room of Light',image:'/cyber/room.png',intro:'把家具放回平面图之前，先看看一天的光会落在哪里。',body:['画一张窗边的小草图，标出上午最亮的位置，也记下傍晚最先暗下来的角落。读书时需要的是纸面上的光；坐在沙发上，更在意的是眼前有没有刺眼的反光。','在工作台里保留两种摆法：一次让座位面对窗，一次让光从侧面进来。切换到俯视图，看哪一种既留出了走路的空间，也保住了喜欢的那一束光。']},
 {label:'布局笔记',title:'给日常留一条小径',en:'Paths Through Home',image:'/cyber/plan.png',intro:'从门口走到书桌，顺手的路线藏在家具之间的留白里。',body:['从门口出发，在平面图上连起放包、拉开椅子和取书的位置。线在哪里拐弯，哪里就值得停下来想一想。','把椅子画在使用中的位置，而不只画收进桌下的样子。再打开柜门看看：一条空着时漂亮的过道，是否在两件事同时发生时依然好走？']},
 {label:'家具档案',title:'一把酒红折椅的去处',en:'The Folding Chair',image:'/retro/archive-chair.png',intro:'搬家清单里最轻的一件，也值得拥有一个自己的位置。',body:['这把折椅最容易被忽略的尺寸，是打开以后椅背到前脚的距离。把它摆在地上实测一次，再记录折叠后的厚度，两组数字分别对应使用和收纳。','酒红色本身已经是一个小小的视觉重心。先把它放在浅色墙前，周围少添一点东西，再从房门口回望，看看它是否正好落在视线里。']},
];
export default function RoomJournal(){
 const [index,setIndex]=useState(0),dialog=useRef<HTMLDialogElement>(null);
 const read=(i:number)=>{setIndex(i);dialog.current?.showModal()};
 const post=posts[index];
 return <section className="rj" id="journal"><header className="rj-nav"><a href="#journal"><BookOpen size={21}/> Roomwise Journal</a><nav><a href="#entries">文章目录</a><a href="#studio">工作台 ↗</a></nav></header>
 <div className="rj-hero"><div><small>精选手记　/　NO. 01</small><h1>Roomwise Journal</h1><h2>{posts[0].title}</h2><p>{posts[0].intro}</p><button onClick={()=>read(0)}>阅读全文 <ArrowRight size={16}/></button></div></div>
 <section className="rj-index" id="entries"><h2>Field Notes <span>空间手记</span></h2><div className="rj-grid">{posts.map((p,i)=><article key={p.en}><header><span>{p.label}</span><small>0{i+1}</small></header><div className="rj-body"><h3><button onClick={()=>read(i)}>{p.en}</button></h3><strong>{p.title}</strong><p>{p.intro}</p><button className="rj-link" onClick={()=>read(i)} aria-label={'阅读：'+p.title}>阅读手记 <ArrowRight size={16}/></button></div><div aria-hidden="true" className="rj-motif"><Sparkles/><Flower2/></div></article>)}</div></section>
 <dialog ref={dialog} aria-labelledby="rj-story"><button className="rj-close" aria-label="关闭文章" onClick={()=>dialog.current?.close()}><X/></button><small>{post.label}</small><h2 id="rj-story">{post.title}</h2><img alt={post.title} src={post.image}/>{post.body.map(t=><p key={t}>{t}</p>)}</dialog></section>;
}
