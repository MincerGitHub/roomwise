import {useId,useLayoutEffect,useRef,type ReactNode} from 'react';
import {createPortal} from 'react-dom';
import {X} from 'lucide-react';
import './workspace-modal.css';

/** Keep dialogs in the browser's top layer, outside the clipped 3D canvas. */
type Props={title:string;wide?:boolean;className?:string;eyebrow?:string;closeLabel?:string;closeDisabled?:boolean;onClose:()=>void;children:ReactNode};
export default function WorkspaceModal({title,wide,className,eyebrow,closeLabel='关闭窗口',closeDisabled=false,onClose,children}:Props){
 const ref=useRef<HTMLDialogElement>(null),heading=useId();
 useLayoutEffect(()=>{
  const dialog=ref.current!,previous=document.activeElement as HTMLElement|null;
  dialog.showModal();
  const overflow=document.documentElement.style.overflow;
  document.documentElement.style.overflow='hidden';
  return()=>{dialog.close();document.documentElement.style.overflow=overflow;if(previous?.isConnected)previous.focus({preventScroll:true});};
 },[]);
 const target=document.fullscreenElement||document.querySelector('.app-shell')||document.body;
 return createPortal(<dialog ref={ref} className={`modal workspace-modal${wide?' wide':''}${className?` ${className}`:''}`} aria-labelledby={heading}
  onCancel={event=>{event.preventDefault();event.stopPropagation();if(!closeDisabled)onClose();}}
  onClick={event=>{if(event.target===event.currentTarget&&!closeDisabled)onClose();}}>
  <div className="modal-heading"><div>{eyebrow&&<span className="eyebrow">{eyebrow}</span>}<h2 id={heading}>{title}</h2></div><button className="icon-btn" type="button" aria-label={closeLabel} disabled={closeDisabled} onClick={onClose}><X size={19}/></button></div>
  <div className="workspace-modal-body">{children}</div>
 </dialog>,target);
}
