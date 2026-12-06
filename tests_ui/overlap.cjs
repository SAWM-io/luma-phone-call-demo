/* Two-track UI contract fixtures: no microphone or external services. */
const assert=require('node:assert/strict'),path=require('node:path'),fs=require('node:fs');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const root=path.resolve(__dirname,'..');
(async()=>{
 const browser=await chromium.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--mute-audio','--disable-background-networking']});
 try{
  const page=await browser.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.route('http://127.0.0.1:8791/**',async route=>{
   const p=new URL(route.request().url()).pathname;
   if(p==='/api/status')return route.fulfill({json:{can_start:true,enrolled:true,overlap:{enabled:true,available:true,beta:true},modele:{ok:true},memoire:{ok:true}}});
   if(p==='/api/supervision')return route.fulfill({json:{call:null,overlap:{enabled:true,available:true,beta:true,last_analysis:{status:'overlap',track_count:2,compute_ms:200}}}});
   const file=p==='/'?'index.html':p.slice(1);
   if(!['index.html','app.js','style.css','assets/favicon-sawm-company.svg'].includes(file))return route.fulfill({status:404});
   return route.fulfill({path:path.join(root,file),contentType:file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':'text/html'});
  });
  await page.goto('http://127.0.0.1:8791/');
  await page.locator('#overlap-status').filter({hasText:'provisoires'}).waitFor();
  const proof=await page.evaluate(()=>{
   const before={identity,key:currentSpeakerKey};
   const ok=separatedRows([
    {turn_id:'split-1',speaker_id:'separated_track_1',name:'Camille',text:'Je propose mardi.',recognition:'separated_audio',verified:false},
    {turn_id:'split-2',speaker_id:'separated_track_2',name:'TGPT',text:'Je préfère vendredi.',recognition:'separated_audio',verified:false}
   ]);
   const invalid=separatedRows([{turn_id:'bad-1',text:'Interdit',recognition:'separated_audio',verified:true},{turn_id:'bad-2',text:'Interdit',recognition:'separated_audio',verified:false}]);
   return {ok,invalid,before,after:{identity,key:currentSpeakerKey}};
  });
  assert.equal(proof.ok,true);assert.equal(proof.invalid,false);assert.deepEqual(proof.before,proof.after);
  assert.equal(await page.locator('#transcript li').count(),2);
  assert.match(await page.locator('#transcript').innerText(),/Camille · attribution provisoire/);
  assert.match(await page.locator('#transcript').innerText(),/TGPT · attribution provisoire/);
  assert.ok(!(await page.locator('#transcript').innerText()).includes('voix reconnue'));
  assert.equal(await page.locator('#transcript [data-source="separated_audio"]').count(),2);
  await page.setViewportSize({width:390,height:844});
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  assert.deepEqual(errors,[]);
  const result={simulated_services:true,microphone_used:false,external_calls:0,two_provisional_rows:true,source_retained:true,no_owner_authority:true,invalid_verified_track_rejected:true,mobile_layout:true,javascript_errors:0};
  console.log(JSON.stringify(result));if(process.env.LUMA_UI_PROOF)fs.writeFileSync(process.env.LUMA_UI_PROOF,JSON.stringify(result,null,2));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
