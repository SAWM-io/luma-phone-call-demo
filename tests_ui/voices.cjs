/* UI-only scoring fixtures: no microphone, credentials or external provider calls. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const root=path.resolve(__dirname,'..');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--mute-audio','--disable-background-networking']});
 try{
  const page=await browser.newPage(),errors=[];let ambiguous=false;
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('http://127.0.0.1:8791/**',async route=>{
   const url=new URL(route.request().url()),p=url.pathname;
   if(p==='/api/status')return route.fulfill({json:{can_start:true,enrolled:true,modele:{ok:true},memoire:{ok:true}}});
   if(p==='/api/supervision')return route.fulfill({json:{call:{phase:'ecoute',identity:'guest',speakers:[{speaker_id:'owner',declared_name:'Camille',persistent:true},{speaker_id:'g',declared_name:'TGPT',persistent:false}]},voice_tracking:{candidate:ambiguous?null:'owner',provisional:true,native_pending:ambiguous,at_ms:Date.now(),calibrated_probability:false,candidates:[{speaker_id:'owner',score:.821},{speaker_id:'g',score:ambiguous?.805:.191}]}}});
   const file=p==='/'?'index.html':p.slice(1);
   if(!['index.html','app.js','style.css','assets/favicon-sawm-company.svg'].includes(file))return route.fulfill({status:404});
   return route.fulfill({path:path.join(root,file),contentType:file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':'text/html'});
  });
  await page.goto('http://127.0.0.1:8791/');
  await page.getByText('Camille · 82.1 %',{exact:true}).waitFor();
  assert.equal(await page.locator('#voice-matches progress').count(),2);
  assert.match(await page.locator('#voice-match-state').innerText(),/Camille.*provisoire/);
  assert.match(await page.locator('#supervision').innerText(),/n’est pas une probabilité/);
  ambiguous=true;
  await page.getByText('TGPT · 80.5 %',{exact:true}).waitFor({timeout:5000});
  assert.match(await page.locator('#voice-match-state').innerText(),/incertaine.*Basira en cours/);
  assert.deepEqual(errors,[]);
  const proof={simulated_scoring:true,external_calls:0,microphone_used:false,owner_and_guest_indices:true,provisional_label:true,uncertain_and_native_pending_states:true,javascript_errors:0};
  if(process.env.LUMA_UI_PROOF)fs.writeFileSync(process.env.LUMA_UI_PROOF,JSON.stringify(proof,null,2));
  console.log(JSON.stringify(proof));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
