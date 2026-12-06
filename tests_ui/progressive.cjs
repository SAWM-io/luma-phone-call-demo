/* Actual browser capture with synthetic PCM and controlled local API fixtures.
 * Sixteen seconds of logical audio are fed faster than wall time; no physical
 * microphone, TTS, Cloud Basira, model request, or external network is used.
 */
'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const root=process.env.LUMA_UI_DIR||path.resolve(__dirname,'..');
const origin='http://127.0.0.1:8791';
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function until(check,message){
  const end=Date.now()+5000;
  while(!check()){if(Date.now()>end)throw Error(message);await pause(10);}
}
async function main(){
  const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    headless:true,args:['--mute-audio','--disable-background-networking','--disable-component-update','--no-first-run']});
  const gates=[],arrivals=[],responds=[],aborted=[],errors=[];
  let ownerResponse=false,monitorState={mode:'single',participant_count:1},speakerUpdates=[];
  try{
    const page=await browser.newPage();
    page.on('pageerror',error=>errors.push(error.message));
    page.on('requestfailed',request=>{if(request.url().endsWith('/api/listen'))aborted.push(request.failure()?.errorText);});
    await page.addInitScript(()=>{
      window.fixtureSockets=[];window.physicalMicrophoneRequests=0;
      Object.defineProperty(navigator.mediaDevices,'getUserMedia',{value:async()=>{
        window.physicalMicrophoneRequests++;throw Error('Physical microphone forbidden in this fixture.');
      }});
      window.WebSocket=class{
        static OPEN=1;
        constructor(){this.readyState=1;this.bufferedAmount=0;this.sent=[];window.fixtureSockets.push(this);queueMicrotask(()=>this.onopen?.());}
        send(payload){this.sent.push(payload);}
        close(){this.readyState=3;}
      };
    });
    await page.route('**/*',async route=>{
      const request=route.request(),url=new URL(request.url());
      assert.equal(url.origin,origin,'Only the simulated local application may be accessed.');
      const pathname=url.pathname;
      if(pathname==='/api/status')return route.fulfill({json:{can_start:true,enrolled:true,needs_consent:false,
        overlap:{enabled:true,available:true,beta:true},modele:{ok:true},memoire:{ok:true}}});
      if(pathname==='/api/supervision')return route.fulfill({json:{call:{id:'fixture-call',identity:'pending',speakers:[]},voice_progress:[],conversation_monitor:monitorState,
        speaker_updates:speakerUpdates,dossier_state:{topics:2},call_dossiers:[
          {label:'Free FA-100',status:'closed',quotes:[{label:'Camille',text:'Ce dossier est terminé.'}]},
          {label:'Luxembourg',status:'ongoing',quotes:[{label:'Alice',text:'Le budget reste à vérifier.'}]}]}});
      if(pathname==='/api/listen'){
        assert.equal(request.headers()['x-appel-local'],'1');
        const body=request.postDataJSON(),index=arrivals.length;
        assert.equal(body.call_id,'fixture-call');assert.equal(body.interruption,false);
        assert.equal(Buffer.from(body.audio,'base64').length,8*32000,'Each forced chunk must preserve eight seconds of original PCM.');
        assert.ok(!arrivals.some(item=>item.turn_id===body.turn_id));arrivals.push(body);
        await new Promise(resolve=>{gates[index]=resolve;});
        const rows=index===0?[
          {turn_id:body.turn_id,speaker_id:'speaker_alice',name:'Alice',text:'Premier extrait, le rendez-vous est mardi.',recognition:'live_audio',verified:false}
        ]:[
          {turn_id:body.turn_id+'_1',speaker_id:'speaker_alice',name:'Alice',text:'Deuxième extrait, je propose dix heures.',recognition:'separated_audio',verified:false},
          {turn_id:body.turn_id+'_2',speaker_id:'speaker_tgpt',name:'TGPT',text:'Je préfère onze heures.',recognition:'separated_audio',verified:false}
        ];
        return route.fulfill({json:{heard:rows.map(row=>row.text).join('\n'),separated_transcripts:rows,
          voice_progress:[{speaker_id:'speaker_alice',name:'Alice',ready:true,unique_ms:3600,observations:2}],
          call_context:{user_events:index===0?1:3},identity:'pending',memory_write:'temporary'}});
      }
      if(pathname==='/api/respond'){
        const body=request.postDataJSON();responds.push(body);
        assert.equal(arrivals.length,2);assert.equal(body.call_id,'fixture-call');
        assert.ok(!arrivals.some(item=>item.turn_id===body.turn_id),'Response ID must differ from audio IDs.');
        if(ownerResponse)return route.fulfill({json:{heard:'',say:'',ton:'pose',identity:'owner',speaker_state:'known',
          speaker_id:'owner',speaker_name:'Camille',speaker_scope:'person/private',memory_write:'queued',segment_id:null}});
        return route.fulfill({json:{heard:'',say:'',ton:'pose',identity:'guest',speaker_state:'uncertain',
          speaker_scope:'call/shared',memory_write:'temporary',segment_id:null}});
      }
      if(pathname==='/api/dialogue'||pathname==='/api/dialogue/stream')throw Error('No final dialogue/LLM request is allowed while these long chunks are captured.');
      if(pathname==='/api/metrics'||pathname==='/api/hangup'||pathname==='/api/interrupt')return route.fulfill({json:{ok:true}});
      const file=pathname==='/'?'index.html':pathname.slice(1);
      if(!['index.html','app.js','style.css','assets/favicon-sawm-company.svg'].includes(file))return route.fulfill({status:404});
      return route.fulfill({path:path.join(root,file),contentType:file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':'text/html'});
    });
    await page.goto(origin);
    await page.waitForFunction(()=>window.eval('info')?.overlap?.enabled===true);
    await page.locator('#metric-listening-mode').filter({hasText:'Une voix suivie'}).waitFor();
    assert.match(await page.locator('#metric-listening-mode').innerText(),/1 voix observée/);
    await page.evaluate(()=>{
      call='fixture-call';seq=42;generation=1;answerReady=true;identity='pending';
      audioCtx={sampleRate:16000,currentTime:0,state:'running'};
      stream={active:true,getTracks:()=>[]};node={disconnect(){}};micStage='ready';
      echo={clean:mic=>mic};arm(seq);paint('listening','Capture simulée.');
      window.feedSound=seconds=>{
        const frame=new Float32Array(320),reference=new Float32Array(320);
        for(let i=0;i<frame.length;i++)frame[i]=.11*Math.sin(i*.107)+.06*Math.sin(i*.183)+.025*Math.sin(i*.251);
        for(let n=0;n<Math.round(seconds/.02);n++)onSound(frame,reference);
      };
      window.feedSound(4);
    });
    await page.evaluate(()=>{
      window.fixtureSockets[0].onmessage({data:JSON.stringify({type:'speaker_progress',call_id:call,turn_id:take.id,
        items:[{speaker_id:'speaker_alice',name:'Alice',ready:false,unique_ms:1800,observations:1}]})});
    });
    assert.match(await page.locator('#voice-progress').innerText(),/Alice.*1.8.*collecte en parallèle/);
    await page.evaluate(()=>window.feedSound(4));
    await until(()=>arrivals.length===1,'First eight-second listen request was not sent.');
    assert.equal(responds.length,0);
    const firstCapture=await page.evaluate(()=>({pending:captureJobs.size,active:stream.active,work:work?.id||null,take:take.id}));
    assert.equal(firstCapture.pending,1);assert.equal(firstCapture.active,true);assert.equal(firstCapture.work,null);
    assert.notEqual(firstCapture.take,arrivals[0].turn_id);
    await page.evaluate(()=>window.feedSound(4));
    await page.evaluate(()=>window.feedSound(4));
    await until(()=>arrivals.length===2,'Second chunk did not reach listen while the first was delayed.');
    assert.equal(aborted.length,0);assert.equal(responds.length,0);
    assert.equal(await page.evaluate(()=>captureJobs.size),2);
    await page.evaluate(()=>{
      const old=window.fixtureSockets[0];
      old.onmessage({data:JSON.stringify({type:'speaker_progress',call_id:call,turn_id:'older-audio-turn',
        items:[{speaker_id:'speaker_alice',name:'Alice',ready:true,unique_ms:3600,observations:2}]})});
      window.pendingResponse=respondToCaptured(seq);
    });
    assert.match(await page.locator('#voice-progress').innerText(),/Alice.*référence temporaire prête/);
    assert.equal(await page.evaluate(()=>identity),'pending');assert.equal(await page.evaluate(()=>currentSpeakerKey),'');
    await pause(30);assert.equal(responds.length,0,'Response must wait for every pending ingest.');
    gates[0]();await page.locator('#transcript [data-source="live_audio"]').waitFor();
    assert.equal(responds.length,0,'Response must not run after only the first chunk.');
    gates[1]();await page.evaluate(()=>window.pendingResponse);
    await until(()=>responds.length===1,'The shared response was not requested after both ingests finished.');
    const captions=await page.locator('#transcript li').allTextContents();
    assert.equal(captions.length,3);assert.match(captions[0],/Premier extrait/);
    assert.match(captions[1],/Deuxième extrait/);assert.match(captions[2],/Je préfère onze heures/);
    assert.ok(captions.every(text=>text.includes('attribution provisoire')));
    assert.equal(await page.locator('#transcript [data-source="live_audio"]').count(),1);
    assert.equal(await page.locator('#transcript [data-source="separated_audio"]').count(),2);
    assert.equal(await page.evaluate(()=>identity),'guest');assert.equal(await page.evaluate(()=>captureJobs.size),0);
    await page.evaluate(()=>capturedRows([{turn_id:'pending_short_reply',speaker_id:'unknown',name:'Voix non attribuée',
      text:'Parfait.',recognition:'live_audio',verified:false}]));
    speakerUpdates=[{turn_id:'pending_short_reply',speaker_id:'owner',name:'Camille',verified:false,
      recognition:'continuity_pending',source:'conversation_continuity'}];
    await page.evaluate(()=>supervision());
    assert.match(await page.locator('#transcript [data-turn-id="pending_short_reply"] b').innerText(),/Camille.*suivi provisoire/);
    assert.equal(await page.evaluate(()=>identity),'guest','A provisional label cannot open personal memory.');
    await page.getByText('Sujet suivi dans cet appel',{exact:true}).click();
    assert.match(await page.locator('#call-dossiers').innerText(),/Free FA-100.*Terminé/s);
    assert.match(await page.locator('#call-dossiers').innerText(),/Luxembourg.*En cours/s);
    speakerUpdates=[{turn_id:'pending_short_reply',speaker_id:'owner',name:'Camille',verified:true,source:'native_full_utterance'}];
    await page.evaluate(()=>supervision());
    assert.match(await page.locator('#transcript [data-turn-id="pending_short_reply"] b').innerText(),/Camille.*voix reconnue/);
    assert.equal(await page.evaluate(()=>identity),'guest','Historical correction cannot switch the current voice.');
    speakerUpdates=[];
    assert.equal(await page.evaluate(()=>stream.active),true);assert.equal(await page.evaluate(()=>window.physicalMicrophoneRequests),0);
    monitorState={mode:'multiple',participant_count:2};
    await page.evaluate(()=>supervision());
    await page.locator('#metric-listening-mode').filter({hasText:'Plusieurs voix détectées'}).waitFor();
    assert.match(await page.locator('#metric-listening-mode').innerText(),/2 voix observée/);
    const ownerRows=await page.evaluate(()=>{
      const accepted=capturedRows([{turn_id:'verified_owner_capture',speaker_id:'owner',name:'Camille',
        text:'Question entendue dans une prise complète et propre.',recognition:'live_audio',verified:true}]);
      const separatedRejected=!capturedRows([{turn_id:'forbidden_verified_stem',speaker_id:'owner',name:'Camille',
        text:'Cette attribution ne peut pas être certifiée.',recognition:'separated_audio',verified:true}]);
      const guestRejected=!capturedRows([{turn_id:'forbidden_verified_guest',speaker_id:'speaker_alice',name:'Alice',
        text:'Cette attribution ne peut pas être certifiée.',recognition:'live_audio',verified:true}]);
      return {accepted,separatedRejected,guestRejected,identity};
    });
    assert.deepEqual(ownerRows,{accepted:true,separatedRejected:true,guestRejected:true,identity:'guest'});
    assert.match(await page.locator('#transcript [data-turn-id="verified_owner_capture"] b').innerText(),/Camille.*voix reconnue/);
    ownerResponse=true;
    await page.evaluate(async()=>{pendingCapturedReply=true;await respondToCaptured(seq);});
    assert.equal(responds.length,2);assert.equal(await page.evaluate(()=>identity),'owner');
    assert.equal(await page.evaluate(()=>currentSpeakerKey),'owner');
    assert.match(await page.locator('#call-identity').innerText(),/Voix reconnue pour cet appel/);
    const separatedLabels=await page.locator('#transcript [data-source="separated_audio"] b').allTextContents();
    assert.ok(separatedLabels.every(text=>text.includes('attribution provisoire')));
    assert.equal(await page.locator('#transcript [data-turn-id^="forbidden_verified_"]').count(),0);
    const before=await page.locator('#voice-progress').innerText();
    await page.evaluate(()=>{
      const previous=window.fixtureSockets[0];call='new-call';seq++;arm(seq);openAudioStream(take);
      previous.onmessage({data:JSON.stringify({type:'speaker_progress',call_id:'fixture-call',items:[{name:'STALE_OLD_CALL',ready:true,unique_ms:12000}]})});
      window.fixtureSockets.at(-1).onmessage({data:JSON.stringify({type:'speaker_progress',call_id:'fixture-call',items:[{name:'STALE_WRONG_CALL',ready:true,unique_ms:12000}]})});
    });
    assert.equal(await page.locator('#voice-progress').innerText(),before);
    assert.ok(!(await page.locator('#voice-progress').innerText()).includes('STALE_'));
    assert.deepEqual(errors,[]);assert.deepEqual(aborted,[]);
    const result={simulated_services:true,logical_audio_seconds:16,microphone_used:false,external_calls:0,
      actual_vad_and_eight_second_boundary:true,second_chunk_captured_while_first_pending:true,
      ingest_not_cancelled_by_following_speech:true,no_premature_response:true,ingest_order_preserved:true,
      one_and_two_track_rows_retained:true,ready_voice_is_temporary:true,provisional_rows_do_not_authorize_owner:true,
      verified_owner_live_capture_labeled:true,owner_response_keeps_owner_state:true,verified_separated_stem_rejected:true,
      adaptive_single_and_multiple_counts_visible:true,provisional_continuity_label_without_private_authority:true,
      historical_label_correction_keeps_current_identity:true,closed_and_current_topics_visible:true,
      response_waits_for_both_chunks:true,microphone_stays_active:true,
      cross_call_progress_ignored:true,javascript_errors:0};
    console.log(JSON.stringify(result,null,2));
    if(process.env.LUMA_UI_PROOF)fs.writeFileSync(process.env.LUMA_UI_PROOF,JSON.stringify(result,null,2));
  }finally{
    for(const release of gates)release?.();await browser.close();
  }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
