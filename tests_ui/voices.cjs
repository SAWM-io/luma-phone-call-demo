/* UI-only scoring fixtures: no microphone, credentials or external provider calls. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const root=path.resolve(__dirname,'..');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,args:['--mute-audio','--disable-background-networking']});
 try{
  const page=await browser.newPage(),errors=[];let ambiguous=false,late=false;
  await page.addInitScript(()=>{
    window.fixtureSockets=[];
    window.WebSocket=class {
      static OPEN=1;
      constructor(){this.readyState=1;this.bufferedAmount=0;window.fixtureSockets.push(this);queueMicrotask(()=>this.onopen?.());}
      send(){}close(){this.readyState=3;}
    };
  });
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('http://127.0.0.1:8791/**',async route=>{
   const url=new URL(route.request().url()),p=url.pathname;
   if(p==='/api/status')return route.fulfill({json:{can_start:true,enrolled:true,modele:{ok:true},memoire:{ok:true}}});
   if(p==='/api/supervision')return route.fulfill({json:{call:{id:'fixture-call',phase:'ecoute',identity:'guest',speakers:[{speaker_id:'owner',declared_name:'Camille',persistent:true},{speaker_id:'g',declared_name:'TGPT',persistent:false,voice_ready:true,reference_count:1}]},speaker_updates:late?[{turn_id:'guest-ended',speaker_id:'g',name:'TGPT',verified:false,source:'local_full_utterance',recognition:'local_guest'},{turn_id:'ended-1',speaker_id:'owner',name:'Camille',verified:true,source:'native_full_utterance'},{turn_id:'stale-2',speaker_id:'owner',name:'Camille',verified:true,source:'native_full_utterance'}]:[],voice_tracking:{candidate:ambiguous?null:'owner',provisional:true,native_pending:ambiguous,at_ms:Date.now(),calibrated_probability:false,candidates:[{speaker_id:'owner',score:.821},{speaker_id:'g',score:ambiguous?.805:.191}]}}});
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
  const authority=await page.evaluate(()=>{
    call='fixture-call';seq=42;
    take={id:'voice-1',stamp:42,chunks:[],n:0,rate:48000,wsSent:0};openAudioStream(take);
    window.fixtureSockets[0].onmessage({data:JSON.stringify({type:'speaker_hint',turn_id:'voice-1',name:'Camille',speaker_id:'owner',score:.82,provisional:true})});
    return {identity,key:currentSpeakerKey};
  });
  assert.match(await page.locator('#live-speaker').innerText(),/Camille.*82.0.*provisoire/);
  assert.equal(authority.identity,'pending');assert.equal(authority.key,'');
  await page.evaluate(()=>{
    take={id:'voice-2',stamp:42,chunks:[],n:0,rate:48000,wsSent:0};openAudioStream(take);
    window.fixtureSockets[0].onmessage({data:JSON.stringify({type:'speaker_hint',turn_id:'voice-1',name:'STALE_FORBIDDEN',score:1})});
    const guestRow=note('Vous','Une phrase invitée en attente.');guestRow.dataset.turnId='guest-ended';labelSpeaker(guestRow,null);
    const row=note('Vous','Une phrase en attente d’attribution.');row.dataset.turnId='ended-1';labelSpeaker(row,null);
  });
  assert.ok(!(await page.locator('#live-speaker').innerText()).includes('STALE_FORBIDDEN'));
  late=true;
  await page.locator('#transcript [data-turn-id="ended-1"] b').filter({hasText:'Camille'}).waitFor({timeout:5000});
  assert.match(await page.locator('#transcript [data-turn-id="guest-ended"] b').innerText(),/TGPT.*voix suivie dans cet appel/);
  assert.match(await page.locator('#speaker-worlds').innerText(),/référence vocale prête/);
  assert.equal(await page.evaluate(()=>identity),'pending');
  await page.evaluate(()=>{
    call='new-call';const row=note('Vous','Une autre phrase.');row.dataset.turnId='stale-2';labelSpeaker(row,null);
    take.speakerFinal=true;clearSpeakerHint();
    window.fixtureSockets[1].onmessage({data:JSON.stringify({type:'speaker_hint',turn_id:'voice-2',name:'AFTER_FINAL_FORBIDDEN',score:1})});
  });
  await page.waitForTimeout(1400);
  assert.match(await page.locator('#transcript [data-turn-id="stale-2"] b').innerText(),/non attribué/);
  assert.equal(await page.locator('#live-speaker').isVisible(),false);
  assert.deepEqual(errors,[]);
  const proof={simulated_scoring:true,external_calls:0,microphone_used:false,owner_and_guest_indices:true,provisional_label:true,uncertain_and_native_pending_states:true,live_provisional_name:true,hint_does_not_authorize_memory:true,stale_hint_ignored:true,late_confirmed_row_updated:true,late_guest_row_keeps_temporary_scope:true,guest_reference_visible:true,cross_call_update_ignored:true,javascript_errors:0};
  if(process.env.LUMA_UI_PROOF)fs.writeFileSync(process.env.LUMA_UI_PROOF,JSON.stringify(proof,null,2));
  console.log(JSON.stringify(proof));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
