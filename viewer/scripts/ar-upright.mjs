// Synthetic upright lens for local replay only. No additional scene data.
export function upright(ref,pixels,focal=360) {
  // Approximate overlap with a wider upright lens. Outside the real
  // capture repeat the border pixel, which carries no new scene detail.
  const width=252,height=448;
  const sample=(x,y)=>pixels[Math.max(0,Math.min(ref.height-1,y))*ref.width+
    Math.max(0,Math.min(ref.width-1,x))];
  pixels=Uint8Array.from({length:width*height},(_,j)=>{
    const x=(j%width+.5-width/2)*ref.focal/focal+ref.width/2-.5;
    const y=(Math.floor(j/width)+.5-height/2)*ref.focal/focal+ref.height/2-.5;
    const u=Math.floor(x),v=Math.floor(y),dx=x-u,dy=y-v;
    return Math.round((1-dy)*((1-dx)*sample(u,v)+dx*sample(u+1,v))+
      dy*((1-dx)*sample(u,v+1)+dx*sample(u+1,v+1)));
  });
  return {ref:{...ref,width,height,focal},pixels};
}
