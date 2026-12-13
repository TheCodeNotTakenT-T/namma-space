import {estimatePose,consensus} from './ar-pose.js';

// A bounded corner detector and binary descriptor shared by the camera
// worker and the offline replay. Inputs are greyscale, long edge 448 px.
function corners(gray,w,h,border) {
  const xx=new Float32Array(w*h),xy=new Float32Array(w*h),yy=new Float32Array(w*h);
  const blur=new Uint8Array(w*h),scores=new Float32Array(w*h);
  const horizontal=new Uint16Array(w*h);
  for(let i=2;i<w*h-2;i++) horizontal[i]=gray[i-2]+gray[i-1]+gray[i]+gray[i+1]+gray[i+2];
  for(let i=2*w;i<w*(h-2);i++) {
    blur[i]=Math.round((horizontal[i-2*w]+horizontal[i-w]+horizontal[i]+horizontal[i+w]+horizontal[i+2*w])/25);
    const x=gray[i-w+1]+2*gray[i+1]+gray[i+w+1]-gray[i-w-1]-2*gray[i-1]-gray[i+w-1];
    const y=gray[i+w-1]+2*gray[i+w]+gray[i+w+1]-gray[i-w-1]-2*gray[i-w]-gray[i-w+1];
    xx[i]=x*x; xy[i]=x*y; yy[i]=y*y;
  }
  const sum=(a,i)=>a[i-w-1]+a[i-w]+a[i-w+1]+a[i-1]+a[i]+a[i+1]+a[i+w-1]+a[i+w]+a[i+w+1];
  let max=0;
  for(let y=border;y<h-border;y++) for(let x=border;x<w-border;x++) {
    const i=y*w+x, a=sum(xx,i), b=sum(xy,i), c=sum(yy,i);
    scores[i]=a+c-Math.sqrt((a-c)**2+4*b*b);
    max=Math.max(max,scores[i]);
  }
  const candidates=[];
  for(let i=w;i<w*(h-1);i++) {
    if(scores[i]<Math.max(1500,max*.003)) continue;
    if(scores[i]>=Math.max(scores[i-1],scores[i+1],scores[i-w],scores[i+w],
      scores[i-w-1],scores[i-w+1],scores[i+w-1],scores[i+w+1])) candidates.push(i);
  }
  candidates.sort((a,b)=>scores[b]-scores[a]);
  const keep=[],taken=new Uint8Array(w*h);
  for(const i of candidates) {
    if(taken[i]) continue;
    keep.push(i);
    if(keep.length===460) break;
    for(let j=-4;j<=4;j++) taken.fill(1,i+j*w-4,i+j*w+5);
  }
  return {keep,blur};
}

function bits(v) {
  v-=(v>>>1)&0x55555555;
  v=(v&0x33333333)+((v>>>2)&0x33333333);
  return (((v+(v>>>4))&0x0f0f0f0f)*0x01010101)>>>24;
}

const WORDS=6, TABLES=12, BUCKETS=4096;
const hash=(code,i,t)=>(code[i+(t>>1)]>>>(t%2*16)) & (BUCKETS-1);

export function createMatcher(map,{useNeighbours=true}={}) {
  if(map.version!==1 || map.pairs.length!==192 || map.views.length>128) throw Error('Invalid camera map');
  const count=map.views.reduce((n,v)=>n+v.codes.length/WORDS,0);
  if (!count || count>128*240) throw Error('Invalid landmark count');
  const codes=new Uint32Array(count*WORDS), owner=new Uint8Array(count), offset=[];
  const head=new Int32Array(TABLES*BUCKETS).fill(-1), next=new Int32Array(TABLES*count);
  let index=0;
  map.views.forEach((view,id)=>{
    if(view.points.length*2!==view.codes.length) throw Error('Incomplete camera map');
    codes.set(view.codes,index*WORDS);
    offset.push(index);
    for(let j=0;j<view.codes.length;j+=WORDS,index++) {
      owner[index]=id;
      for(let t=0;t<TABLES;t++) {
        const bucket=t*BUCKETS+hash(codes,index*WORDS,t);
        next[index*TABLES+t]=head[bucket];
        head[bucket]=index;
      }
    }
  });

  function match(gray,width,height,lens,combine=false) {
    const {keep,blur}=corners(gray,width,height,18);
    const groups=map.views.map(()=>[]), code=new Uint32Array(WORDS);
    const seen=new Int32Array(count);
    let token=0;
    for(const scale of [1,.78,1.25]) {
      const offsets=map.pairs.map(pair=>pair.map(v=>Math.round(v*scale)));
      const a=offsets.map(p=>p[1]*width+p[0]), b=offsets.map(p=>p[3]*width+p[2]);
      for(const pixel of keep) {
        const x=pixel%width, y=Math.floor(pixel/width);
        if(Math.min(x,y,width-1-x,height-1-y)<Math.ceil(19*scale)+2) continue;
        code.fill(0);
        for(let k=0;k<192;k++) if(blur[pixel+a[k]]<blur[pixel+b[k]]) code[k>>5]|=1<<(k&31);
        token++;
        let best=51;
        const accepted=[];
        for(let t=0;t<TABLES;t++) {
          for(let j=head[t*BUCKETS+hash(code,0,t)];j>=0;j=next[j*TABLES+t]) {
            if(seen[j]===token) continue;
            seen[j]=token;
            let score=0;
            for(let k=0;k<WORDS && score<=best+6;k++) score+=bits(codes[j*WORDS+k]^code[k]);
            if(score<=best+6 && score<=50) {
              best=Math.min(score,best);
              accepted.push({j,score});
            }
          }
        }
        for(const {j,score} of accepted) if(score<=best+6) {
          const id=owner[j], k=(j-offset[id])*3;
          groups[id].push({u:x+.5-(lens?.cx ?? width/2),v:(y+.5-(lens?.cy ?? height/2))*(lens?.aspect ?? 1),
            point:map.views[id].points.slice(k,k+3),score,pixel,j});
        }
      }
    }
    const ranked=groups.map((group,id)=>{
      const pixels=new Set(), landmarks=new Set();
      let weight=0;
      const matches=group.sort((a,b)=>a.score-b.score).filter(m=>{
        if(pixels.has(m.pixel)||landmarks.has(m.j)) return false;
        pixels.add(m.pixel); landmarks.add(m.j);
        weight+=(55-m.score)**2;
        return true;
      });
      return {id,matches,weight};
    }).sort((a,b)=>b.weight-a.weight);
    let best=null;
    for(const {id,matches} of ranked.slice(0,5)) {
      const pose=estimatePose(map.views[id],matches,width,height,lens);
      if(pose && (!best || pose.inliers>best.inliers)) best=pose;
      if(best?.inliers>=28) break;
    }
    if(combine && (!best || best.inliers<28)) {
      // A narrow phone view can contain parts of several reference views.
      // Fit a single pose to distinct image corners in their common 3D frame.
      const pixels=new Set();
      const pool=ranked.slice(0,5).flatMap(row=>row.matches);
      const shared=(best?consensus(best,pool,5):pool).sort((a,b)=>a.score-b.score)
        .filter(m=>!pixels.has(m.pixel) && pixels.add(m.pixel));
      if(shared.length>=28) {
        const extra=estimatePose(best??map.views[ranked[0].id],shared,width,height,lens);
        if(extra?.inliers>=28 && extra.rms<=1.8) return extra;
      }
    }
    return best;
  }

  return (gray,width,height,lens=null)=>{
    const pose=match(gray,width,height,lens);
    if(width>=height || pose?.inliers>=20) return pose;
    // A landscape map may only overlap the central band of an upright
    // phone view. Try that band at a second resolution before giving up.
    const w=360,h=252,zoom=w/width;
    const scaled=new Uint8Array(w*h);
    for(let y=0;y<h;y++) {
      const v=(y+.5-h/2)/zoom+height/2-.5;
      const j=Math.floor(v)*width, b=v-Math.floor(v);
      for(let x=0;x<w;x++) {
        const u=(x+.5)/zoom-.5, i=Math.floor(u), a=u-i;
        const k=j+i;
        scaled[y*w+x]=Math.round((1-b)*((1-a)*gray[k]+a*gray[k+1])+
          b*((1-a)*gray[k+width]+a*gray[k+width+1]));
      }
    }
    const alt=match(scaled,w,h,lens && {...lens,focal:lens.focal*zoom,
      cx:w/2+(lens.cx-width/2)*zoom,cy:h/2+(lens.cy-height/2)*zoom},useNeighbours);
    // The crop has less independent image detail. Require proportionally
    // stronger support before extrapolating its pose to the whole display.
    if(!alt || alt.inliers<28 || alt.focal/zoom<.58*height) return pose;
    return {...alt,width,height,focal:alt.focal/zoom,rms:alt.rms/zoom};
  };
}
