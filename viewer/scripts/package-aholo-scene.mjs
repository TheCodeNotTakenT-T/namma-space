import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';
import {roomMap} from '../server/room-map.mjs';
import {validateViewerManifest, validateWalk} from '../aholo/saved-walk.js';
import {emptyVenue, validateVenue} from '../src/venue.js';
import {existingInside, newOutputInside, inventoryFiles, collectLicences} from './package-scene.mjs';

const workspace = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const readJSON = async file => JSON.parse(await fs.readFile(file, 'utf8'));
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const PART_BYTES = 24 * 1024 ** 2; // Cloudflare Pages serves files up to 25 MiB

/** The built viewer and the licences that travel with it: {files: [{source, relative}], credits, packages}. */
export async function viewerFiles(root) {
  const prototype = await existingInside(root, path.join(root, 'viewer'), 'Application');
  const dist = await existingInside(prototype, path.join(prototype, 'dist'), 'Built application');
  const files = (await inventoryFiles(dist)).filter(f => f.relative === path.join('aholo','index.html') || f.relative.startsWith('assets' + path.sep));
  if (!files.some(f => f.relative === path.join('aholo','index.html'))) throw Error('Build the Aholo viewer before packaging.');
  const html = await fs.readFile(path.join(dist,'aholo/index.html'),'utf8');
  const scripts = [...html.matchAll(/src="([^"]+\.js)"/g)].map(m => m[1]);
  const code = (await Promise.all(scripts.map(s => fs.readFile(path.resolve(dist,'aholo',s),'utf8')))).join('\n');
  if (!code.includes('Room manifest must be hosted with this viewer.')) throw Error('The viewer build predates portable scenes. Build again.');
  const licences = await collectLicences(prototype, root);
  return {files: [...files, ...licences.files], credits: await fs.readFile(path.join(prototype,'THIRD_PARTY_NOTICES.md'),'utf8'), packages: licences.packages};
}

/** A room as it is hosted: its manifest, and its files [name, contents] with every checksum checked. `setup`: walking setup or null. */
export async function roomFiles(input, m, setup) {
  const assets = {};
  for (const [kind, item] of [['splat',m.splat],['collision',m.collision]]) {
    const file = await existingInside(path.dirname(input), path.join(path.dirname(input), item.file), kind);
    const bytes = await fs.readFile(file);
    if (digest(bytes) !== item.sha256 || (kind === 'splat' && bytes.length !== m.splat.bytes)) throw Error('Changed or incomplete ' + kind + ' file; import the original result again.');
    assets[kind] = bytes;
  }
  // Tagged places and zones (saved from the viewer's tagging tools) travel with the scene; an untagged space
  // gets an empty venue. The manifest names the file without a checksum, so places tagged later on the hosted
  // site (?studio=1, Export) can replace scene/venue.json without packaging again; the viewer validates it.
  let venue;
  try {
    venue = validateVenue(await readJSON(path.join(path.dirname(input), 'venue.json')));
  } catch (error) {
    if (error.code !== 'ENOENT') throw Error('venue.json next to the scene is invalid: ' + error.message);
    venue = emptyVenue(m.title);
  }
  // Deliberate whitelist: no source images, local paths, source reports or raw master PLY.
  const camera = roomMap(path.dirname(input), m);
  const parts = [];
  for (let at = 0; assets.splat.length > PART_BYTES && at < assets.splat.length; at += PART_BYTES)
    parts.push(['preview.spz.' + String(parts.length).padStart(3,'0'), assets.splat.subarray(at, at + PART_BYTES)]);
  const manifest = {version:1,type:'namma-viewer-scene',coordinateSpace:'raw-ply-v1',title:m.title,
    splat:{file:'preview.spz',sha256:m.splat.sha256,bytes:assets.splat.length,...(parts.length ? {parts:parts.length} : {})},
    collision:{file:'collision.glb',sha256:m.collision.sha256,triangles:m.collision.triangles},
    ...(m.initialView ? {initialView:m.initialView} : {}), ...(setup ? {walkingSetup:setup} : {}),
    ...(camera ? {arMap:camera.manifest} : {}),
    venue:{file:'venue.json'},
    metricVerified:false, warning:'Experimental reconstruction. Walking uses the supplied measurement and reviewed surfaces; physical accuracy is not certified.'};
  return {manifest, venue, splatBytes: assets.splat.length, collision: assets.collision, files: [['scene.json',JSON.stringify(manifest,null,2)],
    ...(camera ? [['ar.json',camera.bytes]] : []),
    ...(parts.length ? parts : [['preview.spz',assets.splat]]), ['collision.glb',assets.collision], ['venue.json',JSON.stringify(venue,null,2) + '\n']]};
}

/** Write a site into a new folder: the viewer's files, then [name, contents]. */
export async function writeSite(output, viewer, contents) {
  await fs.mkdir(output, {recursive:true});
  for (const file of viewer.files) {
    const target = path.join(output,file.relative);await fs.mkdir(path.dirname(target),{recursive:true});
    await fs.copyFile(file.source,target,fs.constants.COPYFILE_EXCL);
  }
  for (const [name, text] of [...contents,
    ['THIRD_PARTY_NOTICES.md',viewer.credits], ['license-inventory.json',JSON.stringify(viewer.packages,null,2)],
    ['vercel.json',JSON.stringify({version:2,framework:null,buildCommand:null,outputDirectory:'.',headers:[{source:'/(.*)',headers:[{key:'X-Content-Type-Options',value:'nosniff'},{key:'Cache-Control',value:'no-cache'}]}]},null,2)],
  ]) { await fs.mkdir(path.dirname(path.join(output,name)),{recursive:true}); await fs.writeFile(path.join(output,name),text,{flag:'wx'}); }
}

/** The front door: forwards to the viewer and keeps ?studio=1 and #key=… of an editor link (a meta refresh drops them). */
export const frontDoor = (title, address) => `<!doctype html><html lang="en"><meta charset="utf-8"><link rel="icon" href="data:,"><title>${escapeHtml(title)} · Namma Space</title><script>location.replace('${address}'+location.search.replace(/^\\?/,'&')+location.hash)</script><noscript><meta http-equiv="refresh" content="0;url=${address}"></noscript><a href="${address}">Open the walkthrough</a></html>`;

// Packaging only. This never uploads a room or provisions a host.
// `library` (imported scenes) and `outputRoot` (where the new site may be written) default to the workspace;
// the pipeline points both at its job folder.
export async function packageAholoScene({scenePath, setupPath, output, inspection=false, root=workspace, library, outputRoot}) {
  root = await fs.realpath(root);
  library = library ? await fs.realpath(library) : await existingInside(root, path.join(root, 'data/scene-library'), 'Scene library');
  outputRoot = outputRoot ? await fs.realpath(outputRoot) : root;
  const input = await existingInside(library, path.resolve(scenePath), 'Imported scene');
  const m = validateViewerManifest(await readJSON(input));
  const scene = {splatHash:m.splat.sha256, collisionHash:m.collision.sha256};
  const setup = setupPath ? validateWalk(await readJSON(path.resolve(setupPath)), scene) : null;
  if (!inspection && !setup) throw Error('Download the walking setup from this room first, then select that JSON file.');
  output = path.resolve(output ?? path.join(root, 'output', 'aholo-demo-' + new Date().toISOString().replace(/[:.]/g, '-')));
  await newOutputInside(outputRoot, output);
  const viewer = await viewerFiles(root), room = await roomFiles(input, m, setup);
  await writeSite(output, viewer, [
    ['index.html',frontDoor(m.title,'./aholo/?manifest=../scene/scene.json')],
    ...room.files.map(([name, contents]) => ['scene/' + name, contents]),
    ['README.md',`# Portable Namma Space room\n\nBy team ruakpeedkahem (rpk): Akarsh Shrivastav, Mayan S Hiremath, NIT Goa · https://github.com/TheCodeNotTakenT-T/namma-space\n\nServe this folder over HTTP for local preview or HTTPS for visitors. Start at index.html. Opening a file:// URL will not work.\n\n${setup ? 'Open Walking setup and choose Enter saved walking setup. Floor, scale, height and entrance are included. Surfaces are rebuilt and the entrance checked before movement.' : 'Inspection package only. No saved walking entrance is included.'}\n\nThis package has NOT been published or certified as geometrically accurate. Test the complete walking route and performance on another device before submitting. It contains visible room details; review the scene before sharing. No source photos, master PLY, local paths or cloud logs are included. Keep licenses/ and THIRD_PARTY_NOTICES.md with redistribution.\n\nThis is a static walkthrough, not a hosted video-training service.\n`],
  ]);
  return {output,walkingSetupIncluded:Boolean(setup),published:false,splatBytes:room.splatBytes,collisionBytes:room.collision.length};
}

const escapeHtml = text => text.replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args=process.argv.slice(2), options={};
  try {
    for(let i=0;i<args.length;i++){
      const arg=args[i];if(arg==='--inspection'){options.inspection=true;continue;}
      const names={'--scene':'scenePath','--setup':'setupPath','--output':'output','--library':'library','--output-root':'outputRoot'};
      if(!names[arg]||!args[i+1]||args[i+1].startsWith('--'))throw Error('Use --scene PATH --setup PATH [--output PATH] [--library DIR --output-root DIR].');
      options[names[arg]]=args[++i];
    }
    if(!options.scenePath)throw Error('Choose an imported scene.json.');
    console.log(JSON.stringify(await packageAholoScene(options),null,2));
  } catch(error) {console.error(error.message);process.exitCode=1;}
}
