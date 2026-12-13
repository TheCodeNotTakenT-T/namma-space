import {createMatcher} from '../../src/ar-match.js';

// Only the public site asset crosses the network. No frame leaves this worker.
let match;
self.onmessage = async ({data}) => {
  try {
    if (data.map) {
      const response = await fetch(data.map.url);
      if (!response.ok) throw Error('No visual map');
      const bytes = await response.arrayBuffer();
      const digest = new Uint8Array(await crypto.subtle.digest('SHA-256',bytes));
      const hash = Array.from(digest,b=>b.toString(16).padStart(2,'0')).join('');
      if (hash !== data.map.sha256) throw Error('Camera map changed');
      match = createMatcher(JSON.parse(new TextDecoder().decode(bytes)));
      self.postMessage({ready:true});
      return;
    }
    const {width,height,rgba} = data;
    const gray = new Uint8Array(width*height);
    for (let i=0,j=0;i<gray.length;i++,j+=4) gray[i]=(77*rgba[j]+150*rgba[j+1]+29*rgba[j+2])>>8;
    self.postMessage({pose:match(gray,width,height,data.lens)});
  } catch {
    self.postMessage({failed:true});
  }
};
