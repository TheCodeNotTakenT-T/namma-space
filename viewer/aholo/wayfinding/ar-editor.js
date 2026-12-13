import {h} from './dom.js';
import {pickTag} from '../../src/ar-tag.js';
import {cameraProjector} from '../../src/ar-camera.js';

export function tagEditor(layer,header,route,refresh) {
  let frame=null, hit=null, saving=false, timer;
  const add=h('button',{type:'button',class:'cam-tag'},'Tag');
  const cancel=h('button',{type:'button'},'Cancel');
  const save=h('button',{type:'button'},'Save');
  const hint=h('p',{role:'status'});
  const field=h('input',{'aria-label':'Place name',placeholder:'Place name',maxlength:80,autocomplete:'off'});
  const form=h('div',{class:'cam-tag-form'},field,save,cancel);
  const panel=h('div',{class:'cam-tag-panel',hidden:true},hint,form);
  const area=h('button',{type:'button',class:'cam-target','aria-label':'Tap a surface',hidden:true});
  const dot=h('span',{class:'cam-preview',hidden:true});
  const row=header.querySelector('.cam-search');
  row.insertBefore(add,row.lastChild);
  header.append(panel);
  layer.insertBefore(area,header);layer.insertBefore(dot,header);

  function stop() {
    hit=null;panel.hidden=area.hidden=dot.hidden=true;
    add.disabled=false;field.value='';field.blur();
    layer.classList.remove('tagging');
  }
  add.onclick=()=>{
    clearTimeout(timer);layer.classList.add('tagging');
    panel.hidden=area.hidden=cancel.hidden=false;
    field.hidden=save.hidden=true;
    add.disabled=true;
    hint.textContent='Tap a surface on the object.';
  };
  cancel.onclick=stop;
  area.onclick=event=>{
    if(saving || hit) return;
    const box=layer.getBoundingClientRect();
    const pose=frame && performance.now()-frame.time<350 && frame.pose;
    if(!pose || pose.estimated || pose.manual) {hint.textContent='Wait for a visual match, then tap again.';return;}
    hit=pickTag(route.walk,pose,box.width,box.height,event.clientX-box.left,event.clientY-box.top);
    if(!hit) {hint.textContent='No mapped surface here. Move closer and tap again.';return;}
    hint.textContent='Check the dot · '+hit.distance.toFixed(1)+' m away';
    field.hidden=save.hidden=false;field.focus();
  };
  save.onclick=async()=>{
    if(!hit || saving) return;
    if(!field.value.trim()) {field.focus();return;}
    saving=cancel.disabled=save.disabled=true;
    hint.textContent='Saving…';
    try {
      const updated=await route.saveTag(field.value,hit.raw);
      refresh(updated);
      stop();
      panel.hidden=false;cancel.hidden=field.hidden=save.hidden=true;
      hint.textContent='Saved for visitors. Allow a minute for updates.';
      timer=setTimeout(()=>{panel.hidden=true;},3500);
    } catch(error) {hint.textContent=error.message;}
    finally {saving=cancel.disabled=save.disabled=false;}
  };
  field.onkeydown=e=>{if(e.key==='Enter') save.click();if(e.key==='Escape') cancel.click();};
  return {
    update(pose,time) {
      frame={pose,time};
      add.disabled=!area.hidden || !pose || !!pose.estimated || !!pose.manual;
      const at=hit && pose && !pose.estimated &&
        cameraProjector(pose,layer.clientWidth,layer.clientHeight)(route.walk.toNav(hit.raw));
      dot.hidden=!at?.visible;
      if(!dot.hidden) dot.style.transform=`translate(${at.x}px,${at.y}px)`;
    },
    get active(){return !area.hidden;},
    dispose(){clearTimeout(timer);},
  };
}
