'use strict';
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const dir=process.env.LUMA_UI_DIR||path.resolve(__dirname,'..');
const origin='http://localhost:49387',pause=ms=>new Promise(ok=>setTimeout(ok,ms));
const firstSentence='Je comprends cette inquiétude de réveiller votre voisine.';
const remainingSentences='Avec trois niveaux de luminosité, le plus bas pourrait justement convenir à une lecture discrète dans la couchette, mais je ne peux pas vous garantir qu’il ne gênera personne. Voulez-vous qu’on regarde ensemble ce que vous cherchez à faire ?';
const longAnswer=firstSentence+' '+remainingSentences;
const echoLine='Bonjour Camille, c’est Luma, l’assistante IA. Vous avez une minute ?';
function localSpeechFixture(){
  if(process.env.LUMA_UI_ECHO_WAV)return fs.readFileSync(process.env.LUMA_UI_ECHO_WAV);
  const code=`import asyncio,sys
from voix_luma import VoixLuma
async def fixture():
 v=VoixLuma()
 try: sys.stdout.buffer.write(await v.synthese(sys.argv[1],"chaleureux"))
 finally: await v.close()
asyncio.run(fixture())`;
  const r=require('node:child_process').spawnSync(process.env.PYTHON||'python3',['-B','-c',code,echoLine],{cwd:dir,maxBuffer:8*1024*1024});
  if(r.status!==0||r.stdout?.toString('ascii',0,4)!=='RIFF')throw Error('Fournissez LUMA_UI_ECHO_WAV (voix Kokoro locale) ou installez le moteur local de test.');
  return r.stdout;
}
function voiceWav(seconds){
  const rate=24000,n=Math.ceil(seconds*rate),b=Buffer.alloc(44+2*n);
  b.write('RIFF');b.writeUInt32LE(36+2*n,4);b.write('WAVEfmt ',8);b.writeUInt32LE(16,16);b.writeUInt16LE(1,20);
  b.writeUInt16LE(1,22);b.writeUInt32LE(rate,24);b.writeUInt32LE(rate*2,28);b.writeUInt16LE(2,32);b.writeUInt16LE(16,34);
  b.write('data',36);b.writeUInt32LE(n*2,40);let phase=0;
  for(let i=0;i<n;i++){
    const t=i/rate;phase+=2*Math.PI*(214+37*Math.sin(2.51*t)+17*Math.sin(19*t))/rate;
    const x=(Math.sin(phase)+.48*Math.sin(3*phase)+.19*Math.sin(6.3*phase))*(.75+.23*Math.cos(t*32));
    b.writeInt16LE(Math.round(4200*x),44+i*2);
  }return b;
}
function metrics(audio){
  const b=Buffer.from(audio,'base64');assert.equal(b.length%2,0);
  const bin=160,energy=[];let mark=0;let total=0;
  for(let lo=0;lo+2*bin<=b.length;lo+=2*bin){
    let sum=0,cos=0,sin=0;
    for(let j=0;j<bin;j++){const v=b.readInt16LE(lo+2*j)/32768;sum+=v*v;cos+=v*Math.cos(2*Math.PI*1280*j/16000);sin+=v*Math.sin(2*Math.PI*1280*j/16000);}
    const rms=Math.sqrt(sum/bin);energy.push(rms);
    if(rms>.014){if(total<.15&&2*Math.hypot(cos,sin)/bin>.038)mark++;total+=.01;}
  }
  return {seconds:b.length/32000,voiced:total,first_phoneme_ms:mark*10};
}
async function testPickup(browser){
  const page=await browser.newPage(),calls=[],spoken=[],errors=[];
  let id=0,fail=false,reprise=false;
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{
    window.probe={permission:'denied',requests:0,starts:0,resumes:0,holdAudio:false};
    const realResume=AudioContext.prototype.resume,realStart=AudioBufferSourceNode.prototype.start;
    AudioContext.prototype.resume=function(...args){
      window.probe.resumes++;if(window.probe.holdAudio)return new Promise(()=>{});return realResume.apply(this,args);
    };
    AudioBufferSourceNode.prototype.start=function(...args){window.probe.starts++;return realStart.apply(this,args);};
    Object.defineProperty(navigator.permissions,'query',{configurable:true,value:async()=>({state:'granted'})});
    Object.defineProperty(navigator.mediaDevices,'getUserMedia',{configurable:true,value:async()=>{
      const p=window.probe;p.requests++;
      if(p.permission==='denied')throw new DOMException('Test','NotAllowedError');
      if(p.permission==='pending')await new Promise(resolve=>{p.release=resolve;});
      const ctx=window.eval('audioCtx'),sink=ctx.createMediaStreamDestination();
      window.probe.track=sink.stream.getAudioTracks()[0];return sink.stream;
    }});
  });
  await page.route('**/*',async route=>{
    const url=new URL(route.request().url());if(url.protocol==='blob:')return route.continue();
    assert.equal(url.origin,origin);const file=url.pathname.slice(1);
    if(!file.startsWith('api/')){
      const name=file||'index.html';if(!['index.html','app.js','style.css','assets/favicon-sawm-company.svg'].includes(name))return route.fulfill({status:404});
      return route.fulfill({body:fs.readFileSync(path.join(dir,name)),contentType:{'.js':'application/javascript','.html':'text/html','.css':'text/css','.svg':'image/svg+xml'}[path.extname(name)]});
    }
    let out={ok:true};const b=route.request().method()==='POST'?route.request().postDataJSON():null;
    if(file==='api/status')out={can_start:true,enrolled:true,needs_consent:false,modele:{ok:true},memoire:{ok:true}};
    if(file==='api/start')out={call_id:'t'+(++id),needs_consent:false,enrolled:true,reprise,language:b.language||'fr',contact_name:'Nom privé'};
    if(file==='api/answer'){calls.push(b.call_id);if(fail)return route.fulfill({status:503,json:{detail:'Essai temporaire'}});out={ok:true,reprise,say:reprise?'':'Bonjour, je suis Luma.'};}
    if(file==='api/say'){spoken.push(b.text);return route.fulfill({body:voiceWav(.22),contentType:'audio/wav'});}
    return route.fulfill({json:out});
  });
  const click=id=>page.locator('#'+id).click();
  const state=s=>page.waitForFunction(x=>document.body.dataset.state===x,s,{timeout:6500});
  const start=async()=>{await click('main-action');await state('ringing');};
  const end=async()=>{await click('end');await state('idle');};
  try{
    await page.goto(origin);await start();await click('main-action');await state('muted');
    await page.waitForFunction(()=>window.probe.starts===1&&document.getElementById('media-status').textContent.includes('déjà le micro'));
    assert.deepEqual(calls,['t1']);assert.equal(await page.locator('#mic-action').innerText(),'Activer le micro');
    assert.equal(await page.evaluate(()=>window.eval('ringTimer')===null),true);
    await page.evaluate(()=>{window.probe.permission='allow';});await click('mic-action');await state('listening');
    assert.deepEqual(calls,['t1']);assert.equal(await page.evaluate(()=>window.probe.requests),2);await end();
    reprise=true;await start();await page.evaluate(()=>{window.probe.permission='pending';});await click('main-action');
    await page.waitForFunction(()=>window.probe.starts===2);assert.equal(spoken.at(-1),'Allô ?');
    await page.locator('#mic-action').waitFor({state:'visible',timeout:6500});await click('mic-action');
    assert.deepEqual(calls,['t1','t2']);assert.equal(await page.evaluate(()=>window.probe.requests),3);
    await end();await page.evaluate(()=>window.probe.release());await page.waitForFunction(()=>window.probe.track.readyState==='ended');
    assert.equal(await page.evaluate(()=>window.eval('call')===null&&window.eval('stream')===null),true);
    reprise=false;await start();await page.evaluate(async()=>{window.probe.permission='allow';await window.eval('audioCtx').suspend();window.probe.holdAudio=true;});
    await click('main-action');await page.locator('#audio-action').waitFor({state:'visible',timeout:4000});
    assert.equal(await page.evaluate(()=>window.probe.starts),2);await page.evaluate(()=>{window.probe.holdAudio=false;});
    await click('audio-action');await page.waitForFunction(()=>window.probe.starts===3);await state('listening');assert.equal(calls.length,3);await end();
    fail=true;await start();await click('main-action');await page.waitForFunction(()=>document.body.dataset.state==='ringing'&&document.getElementById('guide').textContent.includes('Essai temporaire'));
    assert.ok(await page.evaluate(()=>window.eval('ringTimer')!==null));fail=false;await click('main-action');await state('listening');
    assert.equal(calls.length,5);assert.equal(new Set(calls).size,4);await end();
    await page.locator('#call-language').selectOption('en');reprise=true;
    const englishStarts=await page.evaluate(()=>window.probe.starts);
    await start();await click('main-action');await state('listening');
    await page.waitForFunction(before=>window.probe.starts>before,englishStarts);
    assert.equal(spoken.at(-1),'Hello?');assert.equal(await page.evaluate(()=>window.eval('callLanguage')),'en');
    assert.equal(await page.locator('#call-language').isDisabled(),true);await end();assert.deepEqual(errors,[]);
    return {salut_audible_micro_refuse:true,reessai_micro_sans_second_decrochage:true,rappel_neutre_si_micro_bloque:true,
      demande_indefinie_un_seul_prompt:true,permission_tardive_apres_fin_piste_arretee:true,sortie_suspendue_reactivee_sur_geste:true,
      vrai_echec_serveur_relance_sonnerie:true,selection_anglaise_avant_decrochage:true};
  }finally{await page.close();}
}

async function main(){
  const kokoro=localSpeechFixture();
  const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    headless:true,args:['--mute-audio','--disable-background-networking','--disable-component-update','--no-first-run']});
  try{
    const timing=process.argv.includes('--delais'),phaseOnly=process.argv.includes('--attente-reponse');const decrochage=(timing||phaseOnly)?{}:await testPickup(browser);if(process.argv.includes('--decrochage'))return decrochage;
    const page=await browser.newPage({viewport:{width:1170,height:870}}),errors=[],events=[],spoken=[],turns=[],interrupts=[],styles=[];
    let nextReply='',tailDelay=310;
    let num=0,enrolled=false,callback=false,guest=false,phase='repos',slow=false,stored=0,hold='',migration=false,attente=null,progressTurn='',delayWait=false;
    const result={decrochage,chrome:await browser.version(),sortie_physique:'muette',micro_physique:false,services_simules:true,appels_externes:0};
    page.on('pageerror',e=>errors.push(e.message));
    await page.addInitScript(()=>{
      window.tracksRequested=0;window.fixtureStops=[];window.fixtureStarts=[];window.fixtureEnds=[];window.fixtureStoppedBuffers=[];
      const originalFetch=window.fetch;
      window.fetch=async(...args)=>{
        if(args[0]==='/api/dialogue/stream'){
          window.fixtureAsked=performance.now();
          if(window.audioEnd!=null)window.fixtureEnds.push((window.eval('audioCtx').currentTime-window.audioEnd)*1000);
        }
        if(args[0]==='/api/answer')window.clickedAnswer=performance.now();
        const response=await originalFetch(...args);
        if(args[0]==='/api/dialogue/stream')window.fixtureReply=performance.now();
        return response;
      };
      const play=AudioBufferSourceNode.prototype.start;
      AudioBufferSourceNode.prototype.start=function(...args){
        window.fixtureStarts.push({ms:performance.now(),length:this.buffer.duration,at:args[0]||0,ctx:this.context.currentTime,reply:window.fixtureReply,asked:window.fixtureAsked});
        return play.apply(this,args);
      };
      const stop=AudioBufferSourceNode.prototype.stop;
      AudioBufferSourceNode.prototype.stop=function(...args){
        window.fixtureStops.push(performance.now());window.fixtureStoppedBuffers.push({length:this.buffer.duration,at:this.context.currentTime});
        return stop.apply(this,args);
      };
      window.fixtureOpenRoom=()=>{
        if(window.fixtureStream)return;
        const a=window.eval('audioCtx'),bus=window.eval('outputBus'),dst=a.createMediaStreamDestination();
        const delay=a.createDelay(.65),echo=a.createGain();delay.delayTime.value=.075;echo.gain.value=.56;
        bus.connect(delay).connect(echo).connect(dst);
        const wall=a.createDelay(.65),reflection=a.createGain(),filter=a.createBiquadFilter();
        wall.delayTime.value=.114;reflection.gain.value=.20;filter.type='lowpass';filter.frequency.value=2400;
        bus.connect(wall).connect(filter).connect(reflection).connect(dst);
        const near=a.createOscillator(),gain=a.createGain();near.frequency.value=710;gain.gain.value=0;
        near.connect(gain).connect(dst);near.start();
        window.fixtureRoom=(seconds,attenuation)=>{delay.delayTime.value=seconds;echo.gain.value=attenuation;};
        window.fixtureTone=(seconds)=>{
          const t=a.currentTime+.02;near.frequency.setValueAtTime(190,t);gain.gain.setValueAtTime(.032,t);gain.gain.setValueAtTime(0,t+seconds);
        };
        window.fixtureVoice=(seconds)=>{
          const t=a.currentTime+.02;window.lastNear=performance.now()+20;
          near.frequency.setValueAtTime(1280,t);near.frequency.setValueAtTime(710,t+.085);
          gain.gain.setValueAtTime(.14,t);gain.gain.setValueAtTime(0,t+seconds);
        };
        window.fixturePhrase=parts=>{
          let t=a.currentTime+.03;
          for(const part of parts){
            if(part<0){t-=part;continue;}
            near.frequency.setValueAtTime(1280,t);near.frequency.setValueAtTime(710,t+.085);
            gain.gain.setValueAtTime(.13,t);t+=part;gain.gain.setValueAtTime(0,t);
          }
          window.audioEnd=t;
        };
        window.fixtureActual=async bytes=>{
          const v=Uint8Array.from(atob(bytes),c=>c.charCodeAt(0)),b=await a.decodeAudioData(v.buffer);
          const samples=b.getChannelData(0),limit=b.sampleRate*.008;let last=-1;
          for(let i=0;i<samples.length;i+=Math.floor(limit)){
            let e=0,hi=Math.min(samples.length,i+Math.floor(limit));
            for(let j=i;j<hi;j++)e+=samples[j]*samples[j];
            if(Math.sqrt(e/(hi-i))>.009)last=hi;
          }
          const n=a.createBufferSource();n.buffer=b;n.connect(dst);
          const t=a.currentTime+.03;window.audioEnd=t+last/b.sampleRate;n.start(t);
        };
        window.fixtureStream=dst.stream;
      };
      Object.defineProperty(navigator.mediaDevices,'getUserMedia',{configurable:true,value:async options=>{
        window.fixtureConstraints=options;window.tracksRequested++;window.fixtureOpenRoom();
        return window.fixtureStream.clone();
      }});
    });
    await page.route('**/*',async route=>{
      const req=route.request(),u=new URL(req.url());if(u.protocol==='blob:')return route.continue();
      assert.equal(u.origin,origin);const p=u.pathname;
      if(!p.startsWith('/api/')){
        const file=p==='/'?'index.html':p.slice(1);
        if(!['index.html','app.js','style.css','assets/favicon-sawm-company.svg'].includes(file)||!fs.existsSync(path.join(dir,file)))return route.fulfill({status:404});
        return route.fulfill({body:fs.readFileSync(path.join(dir,file)),contentType:{'.html':'text/html','.js':'application/javascript','.css':'text/css','.svg':'image/svg+xml'}[path.extname(file)]});
      }
      const b=req.method()==='POST'?req.postDataJSON():null;
      if(b)assert.equal(req.headers()['x-appel-local'],'1');
      let out={};
      if(p==='/api/status')out={can_start:true,enrolled,migration,needs_consent:migration||!enrolled,can_forget:enrolled||migration,modele:{ok:true,modele:'Flash simulé'},memoire:{ok:true}};
      else if(p==='/api/start'){stored=0;out={call_id:'appel-'+(++num),enrolled,migration,needs_consent:migration||!enrolled,reprise:callback||migration};}
      else if(p==='/api/answer'){events.push({answer:b.consent});out={ok:true,reprise:callback,ton:'souriant',say:callback?'':'Bonjour, je suis Luma. Où aimerez-vous utiliser cette lampe ?'};}
      else if(p==='/api/say'){
        assert.ok(typeof b.text==='string'&&typeof b.ton==='string');styles.push(b.ton);spoken.push(b.text);
        if(b.text===echoLine)return route.fulfill({body:kokoro,contentType:'audio/wav'});
        const lengths={'Voyons…':2.523,'Hmm…':2.714,'Attendez…':1.937,[firstSentence]:1.234,[remainingSentences]:.923,[longAnswer]:2.157};
        const seconds=lengths[b.text]||(/longue/.test(b.text)?2.8:/Bonjour/.test(b.text)?1.15:.45);
        if(b.text===firstSentence)await pause(185);
        if(b.text===remainingSentences)await pause(tailDelay);
        if(b.text===longAnswer)await pause(760);
        if(b.text==='Attendez…'&&delayWait){delayWait=false;await pause(1650);}
        try{return await route.fulfill({body:voiceWav(seconds),contentType:'audio/wav'});}
        catch(e){if(!req.failure()&&!String(e).includes('Target page'))throw e;return;}
      }else if(p==='/api/dialogue/stream'){
        assert.ok(b.turn_id&&b.call_id&&typeof b.interruption==='boolean');assert.deepEqual(Object.keys(b).sort(),['audio','call_id','interruption','turn_id']);
        const m=metrics(b.audio);assert.ok(m.voiced>=.12,'clip sans voix '+JSON.stringify({appel:num,tour:turns.length+1,mesures:m,derniere:spoken.at(-1)}));stored+=m.voiced;turns.push({...m,id:b.turn_id,over:b.interruption,call:num});
        progressTurn=b.turn_id;
        if(slow){slow=false;phase='rappel_memoire';attente={texte:'Hmm…',ton:'pensif'};await pause(3300);out={heard:'ancien tour',say:'RÉPONSE PÉRIMÉE',identity:'owner'};}
        else{
          if(hold){
            const mode=hold;hold='';
            const registration=['inscription','identification'].includes(mode);
            phase=registration?mode:mode.startsWith('reponse_')?'reponse':'rappel_memoire';
            const phrases={inscription:'Attendez…',identification:'Voyons…',audible:'Voyons…',doublon:'Voyons…',tardive:'Attendez…',
              reponse_rapide:'Une seconde…',reponse_lente:'Ah oui…',perime:'Attendez…',rotation1:'Hmm…',rotation2:'Attendez…',rotation3:'Voyons…'};
            if(mode==='perime')progressTurn='ancien-tour';if(mode==='tardive')delayWait=true;
            attente={texte:phrases[mode],ton:'pensif'};
            await pause(mode==='reponse_rapide'?250:mode==='reponse_lente'?1600:registration?2050:1130);phase='repos';attente=null;
          }
          const owner=!guest&&stored>=3;const fresh=owner&&!enrolled;enrolled||=owner;
          out={heard:'Phrase ordinaire',say:guest?'Que recherchez-vous pour cette pièce ?':fresh?'C’est enregistré pour notre prochain appel.':owner?'Votre lampe pour le bureau.':'La lampe Luma propose une longue autonomie. Où la placeriez-vous ?',
            ton:guest?'curieux':undefined,identity:owner?'owner':guest&&stored>=3?'guest':'pending',enrolled_now:fresh,recall_ms:owner?33:null};
        }
        if(nextReply){out.say=nextReply;out.ton='empathique';nextReply='';}if(timing)out.say='';
      }else if(p==='/api/interrupt'){assert.ok(b.turn_id);if(phase!=='repos')interrupts.push(b.turn_id);phase='repos';attente=null;}
      else if(p==='/api/progress')out={phase,attente,turn_id:progressTurn};
      else if(p==='/api/hangup'){callback=b.callback;events.push({callback});}
      else if(p==='/api/forget'){enrolled=false;migration=false;}
      else if(p==='/api/supervision')out={events:[],metrics:{}};
      else if(p==='/api/metrics')out={ok:true};
      else throw new Error('Route inattendue '+p);
      if(p==='/api/dialogue/stream')return route.fulfill({body:'data: '+JSON.stringify({type:'result',...out})+'\n\n',contentType:'text/event-stream'});
      try{return await route.fulfill({json:out});}catch(e){if(!req.failure()&&!String(e).includes('Target page'))throw e;}
    });
    const click=s=>page.locator(s).click(),state=s=>page.waitForFunction(x=>document.body.dataset.state===x,s,{timeout:8000});
    async function until(check,label,max=7000){const t=Date.now();while(!check()){if(Date.now()-t>max)throw Error(label);await pause(30);}}
    const voice=seconds=>page.evaluate(x=>window.fixtureVoice(x),seconds);
    const room=(delay,gain)=>page.evaluate(([d,g])=>window.fixtureRoom(d,g),[delay,gain]);
    const audioPlaying=()=>page.waitForFunction(()=>!!window.eval('speaker?.source'),null,{timeout:6000});
    const cutMs=()=>page.evaluate(()=>window.fixtureStops.at(-1)-window.lastNear);
    if(phaseOnly){
      enrolled=true;callback=false;await page.goto(origin);await page.waitForFunction(()=>!document.getElementById('main-action').disabled);
      await click('#main-action');await state('ringing');await page.evaluate(()=>window.fixtureOpenRoom());await click('#main-action');
      await audioPlaying();await state('listening');hold='reponse_rapide';await voice(.38);await until(()=>turns.length===1,'réponse rapide');await state('listening');
      assert.ok(!spoken.includes('Une seconde…'));hold='reponse_lente';await voice(.38);await until(()=>turns.length===2,'réponse lente');
      await until(()=>spoken.includes('Ah oui…'),'hésitation en phase réponse');await audioPlaying();
      const delay=await page.evaluate(()=>{const n=window.fixtureStarts.at(-1);return n.ms-n.asked;});assert.ok(delay>=860&&delay<1350);
      assert.equal(styles[spoken.indexOf('Ah oui…')],'pensif');await voice(.40);await until(()=>interrupts.length===1,'hésitation en phase réponse interruptible');
      await until(()=>turns.length===3,'parole préservée');await state('listening');assert.equal(spoken.filter(x=>x==='Ah oui…').length,1);
      await click('#end');await state('idle');return {reponse_rapide_silencieuse:true,hesitation_unique_reponse_lente_ms:Math.round(delay),ton_pensif_preserve:true,interruption_ciblee:true};
    }
    if(timing){
      enrolled=true;callback=true;
      await page.goto(origin);await page.waitForFunction(()=>!document.getElementById('main-action').disabled);
      const firstRing=async()=>{await click('#main-action');await state('ringing');await page.evaluate(()=>window.fixtureOpenRoom());await click('#main-action');await state('listening');};
      await firstRing();await until(()=>spoken.includes('Allô ?'),'salutation de reprise');await state('listening');
      const hello=await page.evaluate(()=>window.fixtureStarts.at(-1).ms-window.clickedAnswer);
      console.log('Salutation de reprise',Math.round(hello),'ms');
      const bench={salutation_reprise_ms:Math.round(hello),delais_envoi_ms:{},parole_utile_s:{}};
      for(const [name,parts] of Object.entries({allo:[.24],continue:[.95],pause_courte:[.65,-.39,.41],hesitation:[.24,-.49,.62],phrase_kokoro:null})){
        const count=turns.length;
        if(parts)await page.evaluate(parts=>window.fixturePhrase(parts),parts);
        else await page.evaluate(bytes=>window.fixtureActual(bytes),kokoro.toString('base64'));
        await until(()=>turns.length>count,'aucun envoi pour '+name,11000);await state('listening');
        const t=turns.at(-1);if(parts){
          const target=parts.filter(v=>v>0).reduce((a,b)=>a+b,0);
          assert.ok(t.voiced>=target-.10,'phrase amputée pour '+name+': '+t.voiced);
        }else assert.ok(t.voiced>1.5,'voix synthétique non captée');
        await pause(65);assert.equal(turns.length,count+1,'phrase découpée pour '+name);
        bench.delais_envoi_ms[name]=Math.round(await page.evaluate(()=>window.fixtureEnds.at(-1)));
        bench.parole_utile_s[name]=+t.voiced.toFixed(2);
      }
      if(await page.locator('#call-identity').count()){
        assert.equal(await page.locator('#call-identity').innerText(),'Voix reconnue pour cet appel.');
        bench.owner_confirme_visible=true;console.log('État owner affiché après confirmation.');
      }
      await click('#cut');await state('callback');await state('ringing');await click('#main-action');await state('listening');
      const before=spoken.filter(t=>t==='Allô ?').length;await page.evaluate(()=>window.fixturePhrase([.24]));
      await until(()=>turns.length===6,'allô immédiat');await state('listening');await pause(1000);
      assert.equal(spoken.filter(t=>t==='Allô ?').length,before);bench.allo_immediat_sans_chevauchement=true;
      await click('#end');await state('idle');assert.deepEqual(errors,[]);return bench;
    }
    await page.goto(origin);await page.waitForFunction(()=>!document.getElementById('main-action').disabled);
    await click('#main-action');await state('ringing');await page.evaluate(()=>window.fixtureOpenRoom());assert.ok(await page.locator('#consent-row').isVisible());
    assert.ok(await page.locator('#main-action').isDisabled());assert.equal(await page.evaluate(()=>window.tracksRequested),0);
    await click('#consent');await click('#main-action');await state('speaking');await audioPlaying();
    await state('listening');await pause(850);assert.equal(turns.length,0);
    assert.equal(await page.evaluate(()=>window.fixtureConstraints.audio.echoCancellation),true);
    result.capture=await page.evaluate(()=>window.eval('node').constructor.name);assert.equal(result.capture,'AudioWorkletNode');
    result.echo_seul={direct_ms:75,gain_direct:.56,reflexion_ms:114,gain_reflexion:.20,passe_bas_hz:2400,faux_tours:0};
    assert.ok((await page.locator('#call-identity').innerText()).includes('3 secondes'));assert.equal(styles[0],'souriant');await voice(.40);await until(()=>turns.length===1,'premier tour court');
    await state('speaking');await audioPlaying();await room(.145,.74);await pause(350);
    assert.equal(await page.locator('body').getAttribute('data-state'),'speaking');
    await voice(1.38);await state('listening');const firstCut=await cutMs();assert.ok(firstCut>0&&firstCut<245,'coupure TTS '+firstCut);
    await until(()=>turns.length===2,'tour en duplex');assert.equal(turns[1].over,true);assert.ok(turns[1].first_phoneme_ms>=50,'début du mot perdu');
    assert.ok(!styles.includes('pensif'));assert.equal(styles[1],'chaleureux');result.rapide_sans_hesitation=true;assert.equal(interrupts.length,0,'tour livré interrompu côté serveur');await state('speaking');await audioPlaying();hold='inscription';await voice(1.58);
    await until(()=>turns.length===3,'accumulation');await state('listening');
    assert.equal(await page.locator('#call-identity').innerText(),'Voix reconnue pour cet appel.');assert.ok(enrolled&&Math.min(...turns.map(t=>t.voiced))<1);assert.equal(spoken.filter(x=>x.includes('enregistré')).length,1);assert.equal(spoken.filter(x=>x==='Attendez…').length,1);
    result.coupure_tts_ms=Math.round(firstCut);result.premier_phoneme_conserve_ms=turns[1].first_phoneme_ms;
    result.second_echo={retard_ms:145,gain:.74,avant_voix_proche:'aucune interruption'};
    result.inscription_accumulee_s=turns.map(t=>+t.voiced.toFixed(2));assert.ok(!spoken.some(x=>/vérifi|ré[cç]it/i.test(x)));
    slow=true;await voice(.47);await until(()=>turns.length===4,'requête lente');await until(()=>spoken.includes('Hmm…'),'phrase d’attente');await audioPlaying();
    await voice(.56);await state('listening');const fillerCut=await cutMs();assert.ok(fillerCut>0&&fillerCut<245,'coupure pendant rappel '+fillerCut);
    await until(()=>interrupts.length===1,'annulation ciblée');assert.equal(interrupts[0],turns[3].id);await until(()=>turns.length===5,'nouvelle phrase');
    await state('listening');await pause(2200);assert.ok(!(await page.locator('#transcript').innerText()).includes('PÉRIMÉE'));assert.ok(!spoken.includes('RÉPONSE PÉRIMÉE'));
    assert.equal(spoken.filter(s=>s==='Hmm…').length,1);
    result.coupure_phrase_attente_ms=Math.round(fillerCut);result.annulation_ciblee=true;result.reponse_tardive_ecartee=true;
    assert.equal(await page.locator('#last-recall').textContent(),'33 ms');guest=true;
    await voice(.4);await until(()=>turns.length===6,'changement de correspondant dans le même appel');await state('listening');
    assert.equal(await page.locator('#call-identity').innerText(),'Autre voix · contexte séparé de cet appel.');result.indicateur_identite_par_appel=true;
    const guestText=await page.locator('#transcript').innerText();
    assert.ok(guestText.includes('Que recherchez-vous')&&guestText.includes('bureau')&&guestText.includes('enregistré'));
    assert.equal(await page.locator('#last-recall').textContent(),'Aucun');result.fil_partage_conserve_au_changement_de_voix=true;
    await click('#cut');await state('callback');await state('ringing');assert.equal(await page.locator('#consent-row').isVisible(),false);
    await click('#main-action');await state('listening');await voice(.24);await until(()=>turns.length===7,'allô immédiat');await state('listening');
    const journal=await page.locator('#transcript').innerText();assert.ok(journal.includes('Que recherchez-vous')&&!journal.includes('bureau')&&!journal.includes('enregistré'));
    hold='identification';await voice(3.2);await until(()=>turns.length===8,'invité');await page.waitForFunction(()=>document.getElementById('guide').textContent.includes('Vérification de votre voix'));await state('listening');assert.ok(!(await page.locator('#transcript').innerText()).includes('bureau'));
    assert.equal(spoken.filter(x=>x==='Voyons…').length,1);result.courtoisie_inscription_et_identification=true;
    assert.deepEqual(events.filter(x=>'answer'in x).map(x=>x.answer),[true,false]);result.rappel_allo_s=+turns[6].voiced.toFixed(2);result.invite_neutre=true;
    await click('#cut');await state('callback');await state('ringing');
    await page.waitForFunction(()=>window.eval('ringVoices.length')>0);await pause(80);
    await click('#main-action');await state('listening');
    await until(()=>spoken.includes('Allô ?'),'relance du rappel silencieux');await state('listening');await pause(450);
    assert.equal(spoken.filter(x=>x==='Allô ?').length,1);assert.equal(turns.length,8);result.rappel_silencieux_relance_unique=true;result.echo_sonnerie_sans_faux_tour=true;
    const starts=()=>page.evaluate(()=>window.fixtureStarts);
    const baseVoyons=spoken.filter(x=>x==='Voyons…').length,baseAttendez=spoken.filter(x=>x==='Attendez…').length;
    const baseStarts=(await starts()).length;
    const isLength=(node,length)=>Math.abs(node.length-length)<.002;
    hold='audible';await voice(.36);await until(()=>turns.length===9,'tour lent');await state('listening');
    let sounds=await starts();const fill=sounds.slice(baseStarts).find(x=>isLength(x,2.523));assert.ok(fill,'hésitation non jouée');
    result.premiere_hesitation_ms=Math.round(fill.ms-fill.asked);assert.ok(result.premiere_hesitation_ms>=650&&result.premiere_hesitation_ms<930);
    const real=sounds.find(x=>x.ms>fill.ms&&isLength(x,.45));assert.ok(real&&real.reply>fill.ms);
    assert.ok(real.ms-real.reply<225,'réponse après une hésitation déjà entamée');
    result.reponse_apres_hesitation_audible_ms=Math.round(real.ms-real.reply);
    assert.equal(spoken.filter(x=>x==='Voyons…').length,baseVoyons+1);
    hold='tardive';await voice(.36);await until(()=>turns.length===10,'synthèse lente');await state('listening');
    await pause(1500);sounds=await starts();assert.ok(!sounds.slice(baseStarts).some(x=>isLength(x,1.937)),'hésitation synthétisée après la réponse');
    const fast=sounds.at(-1);assert.ok(fast.ms-fast.reply<190,'la synthèse en suspens bloque la réponse');
    result.reponse_pendant_synthese_en_attente_ms=Math.round(fast.ms-fast.reply);
    assert.equal(spoken.filter(x=>x==='Attendez…').length,baseAttendez+1);result.hesitation_tardive_inaudible=true;
    hold='doublon';await voice(.36);await until(()=>turns.length===11,'texte proposé en double');await state('listening');
    assert.equal(spoken.filter(x=>x==='Voyons…').length,baseVoyons+1);result.proposition_deja_entendue_ignoree=true;
    hold='perime';await voice(.36);await until(()=>turns.length===12,'progression périmée');await state('listening');
    assert.equal(spoken.filter(x=>x==='Attendez…').length,baseAttendez+1);result.progression_ancien_tour_ignoree=true;
    for(const mode of ['rotation1','rotation2','rotation3']){
      const count=turns.length;hold=mode;await voice(.36);await until(()=>turns.length>count,mode);await state('listening');
    }
    assert.equal(spoken.filter(x=>x==='Voyons…').length,baseVoyons+2);result.variante_reutilisee_apres_deux_autres=true;
    assert.ok(styles.includes('curieux')&&styles.includes('pensif')&&styles.includes('chaleureux'));
    assert.ok(!/pensif|chaleureux|souriant|curieux/.test(await page.locator('#transcript').innerText()));
    result.ton_reponse_et_attente_transmis=true;
    const edge=await page.evaluate(()=>{
      const short='Je comprends. Oui.';
      const one='M. Martin, Mme Leroy et le Dr. Durand ont choisi la lampe à 19,90 € pour leur table, avec un réglage de 2.5 unités.';
      const quote='La réponse de Mme. Leroy est « Je prends le niveau 2.5. »';
      return [speechParts(short),speechParts(one),speechParts(quote+' Ensuite, elle pourra essayer la lumière sur sa table de lecture.')];
    });
    assert.equal(edge[0].length,1);assert.equal(edge[1].length,1);assert.equal(edge[2][0],'La réponse de Mme. Leroy est « Je prends le niveau 2.5. »');
    const fullWait=await page.evaluate(async text=>{
      const before=performance.now();const res=await fetch('/api/say',{method:'POST',headers:{'Content-Type':'application/json','X-Appel-Local':'1'},body:JSON.stringify({text,ton:'empathique'})});
      await window.eval('audioCtx').decodeAudioData(await res.arrayBuffer());return performance.now()-before;
    },longAnswer);
    const index=spoken.length,atStart=(await starts()).length;
    nextReply=longAnswer;await voice(.37);await until(()=>spoken.includes(remainingSentences),'préparation du reste');await state('listening');
    const chunks=(await starts()).slice(atStart);assert.equal(chunks.length,2);
    assert.ok(isLength(chunks[0],1.234)&&isLength(chunks[1],.923));
    assert.deepEqual(spoken.slice(index),[firstSentence,remainingSentences]);assert.deepEqual(styles.slice(index),['empathique','empathique']);
    assert.ok(chunks[1].ctx<chunks[0].at+chunks[0].length,'suite préparée trop tard pendant la lecture');
    const gapMs=1000*(chunks[1].at-chunks[0].at-chunks[0].length);assert.ok(Math.abs(gapMs)<1,'discontinuité entre phrases '+gapMs);
    assert.equal(await page.locator('#transcript li').filter({hasText:longAnswer}).count(),1);
    result.wav_entier_banc_ms=Math.round(fullWait);result.premiere_phrase_banc_ms=Math.round(chunks[0].ms-chunks[0].reply);
    assert.ok(result.premiere_phrase_banc_ms<result.wav_entier_banc_ms-350);
    result.jonction_programmee_ms=Math.round(gapMs*1000)/1000;result.un_seul_message_replique=true;
    async function interruptLong(delay,alreadyQueued){
      const offset=(await starts()).length;const total=turns.length;tailDelay=delay;nextReply=longAnswer;await voice(.36);
      await until(()=>turns.length>total,'réplique à interrompre');await state('speaking');
      await page.waitForFunction(({offset,queued})=>window.fixtureStarts.length>=offset+(queued?2:1),{offset,queued:alreadyQueued},{timeout:4000});
      await voice(.4);await until(()=>turns.length>=total+2,'prise de parole pendant première phrase');await state('listening');await pause(delay+100);
      const nodes=(await starts()).slice(offset);assert.ok(isLength(nodes[0],1.234));
      if(alreadyQueued){
        const second=nodes.find(x=>isLength(x,.923));assert.ok(second);
        const stopped=await page.evaluate(()=>window.fixtureStoppedBuffers.filter(x=>Math.abs(x.length-.923)<.002).at(-1));
        assert.ok(stopped&&stopped.at<second.at,'suite audible après interruption');
      }else assert.ok(!nodes.some(x=>isLength(x,.923)),'suite tardive devenue audible');
    }
    await interruptLong(310,true);await interruptLong(1300,false);
    result.interruption_annule_suite_programmee_et_en_synthese=true;result.limites_francaises_verifiees=true;
    const asVoice=turns.length,asInterrupt=interrupts.length,asStops=await page.evaluate(()=>window.fixtureStops.length);
    for(const [delay,gain] of [[.075,.56],[.38,.55]]){
      await room(delay,gain);nextReply=echoLine;await voice(.38);await state('speaking');await audioPlaying();
      if(delay===.075){
        await pause(300);await voice(.09);await pause(350);await page.evaluate(()=>window.fixtureTone(.30));
      }
      await state('listening');await pause(760);
    }
    assert.equal(turns.length,asVoice+2,'réenvoi parasite du haut-parleur ou du bruit fixe');
    assert.equal(await page.evaluate(()=>window.fixtureStops.length),asStops,'la voix Kokoro a été coupée');
    assert.equal(interrupts.length,asInterrupt);
    result.vraie_voix_kokoro_sans_auto_coupure=true;result.bruit_bref_et_tonal_sans_faux_tour=true;
    const pendingCount=turns.length;
    hold='silencieux';nextReply='Voici ma réponse après cette pause.';await voice(.40);await until(()=>turns.length===pendingCount+1,'calcul silencieux');
    await voice(.09);await until(()=>spoken.includes('Voici ma réponse après cette pause.'),'réponse conservée malgré le bruit');await state('listening');
    assert.equal(interrupts.length,asInterrupt);assert.equal(turns.length,pendingCount+1);
    result.reponse_silencieuse_conservee_apres_bruit=true;

    await click('#cut');await state('callback');await click('#end');await state('idle');await pause(4100);assert.equal(num,3);
    await page.getByText('Services et empreinte vocale',{exact:true}).click();await click('#forget');await click('#forget');await until(()=>!enrolled,'purge');result.fin_definitive=true;result.purge_confirmee=true;
    migration=true;await page.reload();await state('idle');await page.getByText('Services et empreinte vocale',{exact:true}).click();
    assert.equal(await page.locator('#identity').innerText(),'Sur ce Mac · transfert à confirmer');
    assert.equal(await page.locator('#forget').innerText(),'Supprimer mon empreinte de ce Mac');
    await click('#main-action');await state('ringing');assert.ok(await page.locator('#main-action').isDisabled());
    assert.ok((await page.locator('#consent-copy').innerText()).includes('la même mémoire Basira'));assert.equal(await page.evaluate(()=>window.tracksRequested),0);
    await click('#end');await state('idle');await click('#forget');assert.ok((await page.locator('#forget-info').innerText()).includes('empreinte de ce Mac'));
    await click('#forget');await until(()=>!migration,'purge locale');result.migration_accord_et_suppression_locale=true;
    await page.setViewportSize({width:390,height:844});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    assert.deepEqual(errors,[]);result.erreurs_js=errors.length;return result;
  }finally{await browser.close();}
}
main().then(result=>{
  const json=JSON.stringify(result,null,2);console.log(json);fs.writeFileSync(process.env.LUMA_UI_PROOF||'/private/tmp/sawm-luma-expressive-ui-phrases.json',json+'\n');
}).catch(e=>{console.error(e);process.exitCode=1;});
