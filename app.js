'use strict';
const el = id => document.getElementById(id);
const device = document.querySelector('.device');
let currentSpeakerName='',currentSpeakerKey='',callLanguage='fr';
let conversationSpeaker=null;
let conversationSpeakerRevision=-1;
function updateConversationSpeaker(payload){
  if(!payload||!Object.hasOwn(payload,'conversation_speaker'))return;
  const row=payload.conversation_speaker;
  if(Number.isInteger(row?.revision)){
    if(row.revision<conversationSpeakerRevision)return;
    conversationSpeakerRevision=row.revision;
  }
  conversationSpeaker=row?.confirmed_for_call===true&&typeof row.speaker_id==='string'&&typeof row.label==='string'?row:null;
}
const voiceStatus=document.createElement('p');
voiceStatus.id='call-identity';voiceStatus.hidden=true;voiceStatus.setAttribute('role','status');
el('guide').after(voiceStatus);
const liveSpeaker=document.createElement('p');liveSpeaker.id='live-speaker';liveSpeaker.hidden=true;
liveSpeaker.setAttribute('role','status');el('partial').after(liveSpeaker);
const voiceProgress=document.createElement('ul');voiceProgress.id='voice-progress';voiceProgress.hidden=true;
voiceProgress.setAttribute('aria-label','Construction des références vocales');liveSpeaker.after(voiceProgress);
function paintVoiceProgress(rows){
  if(!Array.isArray(rows))return;
  voiceProgress.replaceChildren();voiceProgress.hidden=!rows.length;
  for(const [index,row] of rows.slice(0,8).entries()){
    const li=document.createElement('li'),bar=document.createElement('progress');
    if(row.candidate_id==='owner'&&!row.speaker_id){
      li.textContent='Profil inscrit · ressemblance détectée, confirmation en cours';voiceProgress.append(li);continue;
    }
    const ms=Number.isFinite(row.unique_ms)?row.unique_ms:row.reference_ms||0;
    bar.max=2000;bar.value=Math.min(2000,Math.max(0,ms));
    const text=(row.name||('Voix '+(index+1)))+' · '+(row.ready?'référence temporaire prête':(ms/1000).toFixed(1)+' / 2 s utiles · collecte en parallèle');
    const label=document.createElement('span');label.textContent=text;bar.setAttribute('aria-label',text);li.append(label,bar);voiceProgress.append(li);
  }
}
function clearSpeakerHint(){liveSpeaker.hidden=true;liveSpeaker.textContent='';}
function paintDossiers(topics,summary){
  const box=el('call-dossiers');box.replaceChildren();
  for(const topic of (Array.isArray(topics)?topics:[]).slice(0,8)){
    const section=document.createElement('section'),title=document.createElement('h4'),quotes=document.createElement('ul');
    const status={ongoing:'En cours',closed:'Terminé',reopened:'Repris'}[topic.status]||'À préciser';
    title.textContent=(topic.label||'Sujet de cet appel')+' · '+status;
    for(const quote of (topic.quotes||[]).slice(-2)){
      const li=document.createElement('li');li.textContent=(quote.candidate_label||quote.label||'Interlocuteur')+' : '+(quote.text||'').slice(0,400);quotes.append(li);
    }
    section.append(title,quotes);box.append(section);
  }
  el('dossier-state').textContent=summary?.topics?(summary.topics+' sujet'+(summary.topics>1?'s':'')+' suivi'+(summary.topics>1?'s':'')+' · classement révisable selon le dialogue'):'Aucun sujet actif.';
}
function paintCallThreads(threads,memory){
  const box=el('call-threads');box.replaceChildren();
  for(const thread of (Array.isArray(threads)?threads:[]).slice(0,9)){
    const section=document.createElement('section'),title=document.createElement('h4'),quotes=document.createElement('ul');
    title.textContent=(thread.label||thread.name||'Voix non attribuée')+(thread.provisional?' · attribution provisoire':'');
    for(const quote of (thread.quotes||[]).slice(-4)){
      const li=document.createElement('li');li.textContent=typeof quote==='string'?quote:quote.text||'';quotes.append(li);
    }
    section.append(title,quotes);box.append(section);
  }
  const m=memory||{};
  el('shared-memory-state').textContent=!m.enabled?(!call?'Aucun appel actif.':'Fils de cet appel sur ce Mac.'):
    'Basira · '+(m.queued||0)+' en file · '+(m.accepted||0)+' reçus · '+(m.confirmed||0)+' confirmés'+
    (m.recall_verified?' · '+m.recall_verified+' passages rappelés et vérifiés':'')+
    (m.dropped?' · '+m.dropped+' événement'+(m.dropped>1?'s':'')+' non accepté'+(m.dropped>1?'s':''):'')+
    (m.last_error?' · synchronisation à vérifier':'');
  el('metric-shared-writes').textContent=m.enabled?
    (m.queued||0)+' en file · '+(m.accepted||0)+' reçus · '+(m.confirmed||0)+' confirmés · '+(m.failed||0)+' en échec':
    'Journal partagé local';
}
function paintSpeakerHint(row){
  liveSpeaker.hidden=false;
  liveSpeaker.textContent=row.name?'Voix en cours : '+row.name+' ?'+(Number.isFinite(row.score)?' · ressemblance '+Math.max(0,Math.min(100,row.score*100)).toFixed(1)+' %':'')+' · provisoire':'Voix en cours d’analyse · attribution en attente.';
}
function paintIdentity(){
  voiceStatus.hidden=!call||!answerReady;
  if(voiceStatus.hidden){voiceStatus.textContent='';return;}
  const text=conversationSpeaker?conversationSpeaker.label+' · interlocuteur suivi'+(conversationSpeaker.confirmation_pending?' · confirmation en parallèle.':conversationSpeaker.kind==='owner'?' · voix reconnue pour cet appel.':' · référence temporaire de cet appel.'):
    identity==='owner'?'Voix reconnue pour cet appel.':identity==='guest'?(currentSpeakerName?currentSpeakerName+' · nom déclaré, contexte séparé de cet appel.':'Autre voix · contexte séparé de cet appel.'):'Vérification du profil inscrit en cours · environ 3 secondes de parole utile, en un ou plusieurs tours.';
  if(voiceStatus.textContent!==text)voiceStatus.textContent=text;
}
const controls = {idle:'Faire sonner', preparing:'Préparation…', ringing:'Décrocher', opening:'Connexion…',
  muted:'Micro coupé',listening:'Micro ouvert', processing:'Luma réfléchit…', speaking:'Luma parle', callback:'Rappel en attente',
  stopping:'Fin de l’appel', unavailable:'Réessayer'};
const stateLabel = {idle:'Ligne au repos', preparing:'Ouverture de la ligne', ringing:'Appel entrant', opening:'Décrochage',
  muted:'Appel décroché · micro coupé',listening:'À votre écoute',
  processing:'Traitement en cours', speaking:'En conversation', callback:'Ligne coupée', stopping:'Fin de l’appel', unavailable:'Ligne indisponible'};
const pendingKey = 'sawm-luma-fin-v1';
let state='idle', seq=0, call=null, info=null, liveSince=0, resume=false;
let audioCtx=null, stream=null, input=null, node=null, mute=null, take=null, ringTimer=null, ringVoices=[];
let callbackTimer=null, busy=false, messages=0, purgeConfirm=false, lastGuide='', finishing=null;
const waiting = new Set();
const mayForget=()=>!!(info?.can_forget||info?.enrolled);
const active = stamp=>stamp===seq && call!==null;
function show(nodes, visible) { nodes.forEach(n=>{el(n).hidden=!visible;}); }
function paint(next, guide='') {
  state=next;device.dataset.state=next;document.body.dataset.state=next;lastGuide=guide; el('call-state').textContent=stateLabel[next];
  el('call-language').disabled=!['idle','callback','unavailable'].includes(next);
  el('guide').textContent=guide; el('action-label').textContent=controls[next];
  el('main-action').disabled= !((next==='ringing'&&(!permissionNeeded||el('consent').checked))||next==='unavailable'||
    (next==='idle'&&info?.can_start&&!finishing));
  show(['main-action'],!['muted','listening','processing','speaking'].includes(next));
  show(['meter'],['listening','speaking','processing'].includes(next));show(['clip'],next==='listening');
  show(['consent-row'],next==='ringing'&&permissionNeeded);
  show(['cut'],!!call && ['opening','muted','listening','processing','speaking'].includes(next));
  show(['end'],!!call||['callback','preparing'].includes(next));
  el('end').textContent=next==='callback'?'Annuler le rappel':'Terminer l’appel';
  el('forget').disabled=!((state==='idle'||state==='unavailable')&&!finishing&&mayForget());
  device.classList.toggle('ringing',next==='ringing');updateClock();paintMedia();paintIdentity();
}
function clearJournal(){el('transcript').replaceChildren();messages=0;el('count').textContent='';el('empty').hidden=false;}
function note(who,text){
  if(typeof text!=='string'||!text.trim())return;
  const row=document.createElement('li'),name=document.createElement('b');name.textContent=who;
  if(who==='Luma')row.dataset.delivery='pending';
  if(who==='Vous')row.className='user';row.append(name,document.createTextNode(text));el('transcript').append(row);
  el('empty').hidden=true;messages++;el('count').textContent=messages+' '+(messages>1?'messages':'message');
  el('transcript').scrollTop=el('transcript').scrollHeight;
  return row;
}
function labelSpeaker(row,name,verified=false,recognition=''){
  if(!row)return;
  if(recognition==='separated_audio'){
    row.className='user';row.querySelector('b').textContent=(name||'Voix séparée')+' · attribution provisoire';return;
  }
  row.className='user';row.querySelector('b').textContent=name?(name+(verified?' · voix reconnue':recognition==='continuity_pending'?' · suivi provisoire':recognition==='local_guest'?' · voix suivie dans cet appel':' · nom déclaré')):'Interlocuteur non attribué';
}
function showOverlap(status){
  const enabled=status?.enabled===true||status?.beta===true&&typeof status?.status==='string';
  const line=el('overlap-status');line.hidden=!enabled;
  if(!enabled)return;
  const latest=status.last_analysis||status;
  line.textContent=latest.track_count===2?'Deux pistes vocales séparées · attributions provisoires':latest.status==='overlap'?'Deux voix détectées · séparation en cours de vérification':latest.status==='uncertain'?'Attribution des voix incertaine · aucun dossier personnel utilisé':latest.status==='unavailable'||status.available===false?'Analyse des voix simultanées indisponible':'Analyse des voix en parallèle · collecte continue par extraits';
  el('metric-overlap').textContent=(latest.track_count===2?'2 pistes provisoires':latest.status||'Prêt')+(Number.isFinite(latest.compute_ms)?' · '+Math.round(latest.compute_ms)+' ms de calcul':'');
}
function separatedRows(items){
  if(!Array.isArray(items)||items.length!==2)return false;
  for(const item of items){
    if(item?.verified!==false||item.recognition!=='separated_audio'||typeof item.text!=='string'||typeof item.turn_id!=='string')return false;
  }
  for(const item of items){
    const row=note('Vous',item.text);row.dataset.turnId=item.turn_id;
    row.dataset.source='separated_audio';labelSpeaker(row,item.name,false,'separated_audio');
    row.title='Transcription issue d’une séparation automatique ; voix et texte à vérifier. Aucun dossier personnel ouvert.';
  }
  el('partial').textContent='';clearSpeakerHint();return true;
}
function capturedRows(items){
  if(!Array.isArray(items)||!items.length||items.length>2)return false;
  if(items.some(item=>!item||!(item.verified===false||item.verified===true&&item.recognition==='live_audio'&&item.speaker_id==='owner')||!['separated_audio','live_audio','continuity_pending'].includes(item.recognition)||typeof item.text!=='string'||typeof item.turn_id!=='string'))return false;
  for(const item of items){
    if(el('transcript').querySelector('[data-turn-id="'+CSS.escape(item.turn_id)+'"]'))continue;
    const row=note('Vous',item.text);row.dataset.turnId=item.turn_id;row.dataset.source=item.recognition;
    labelSpeaker(row,item.recognition==='continuity_pending'?item.candidate_label:item.name,item.verified,item.recognition==='continuity_pending'?'continuity_pending':item.verified?'live_audio':'separated_audio');
  }
  return true;
}
function hideUnplayedReplies(){
  for(const row of el('transcript').children){
    if(row.querySelector('b')?.textContent!=='Luma'||row.dataset.delivery==='played'||row.dataset.delivery==='redacted')continue;
    const name=row.querySelector('b');name.textContent='Ligne';row.replaceChildren(name,document.createTextNode('Réponse interrompue avant sa lecture complète.'));
    row.dataset.delivery='redacted';row.title='Cette réponse non lue ne fait pas partie du fil partagé.';
  }
}
function heardSegment(segmentId,id,clip,ctl,row){
  if(!clip)return;
  if(row){row.dataset.delivery='pending';row.title='Lecture en cours ou en attente.';}
  void clip.finished.then(async played=>{
    if(!played||ctl.signal.aborted){if(row){row.dataset.delivery='interrupted';row.title='Lecture interrompue ; la phrase complète n’est pas ajoutée au fil partagé.';}return;}
    if(row){row.dataset.delivery='played';row.title='Phrase lue.';}
    if(!segmentId)return;
    for(let attempt=0;attempt<2&&call===id;attempt++){
      try{await request('delivered',{call_id:id,segment_id:segmentId});return;}
      catch(e){if(e.http&&e.http<500)return;}
    }
  });
}
function updateClock(){const sec=liveSince?Math.max(0,Math.floor((Date.now()-liveSince)/1000)):0; el('clock').textContent=String(Math.floor(sec/60)).padStart(2,'0')+':'+String(sec%60).padStart(2,'0');}
setInterval(updateClock,1000);
function errText(e){if(e.name==='NotAllowedError')return 'Autorisez le microphone dans votre navigateur puis réessayez.';
  if(e.name==='NotFoundError')return 'Branchez ou sélectionnez un microphone, puis réessayez.';
  return e.message||'Le service local ne répond pas.';}
async function request(path,body,signal){
  const opts=body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-Appel-Local':'1'},body:JSON.stringify(body)};
  const response=await fetch('/api/'+path,{...opts,signal,credentials:'same-origin',cache:'no-store'});
  if(!response.ok){let detail;try{detail=await response.json();}catch{}const msg=detail?.error||detail?.detail;
    const error=new Error(typeof msg==='string'?msg:'Le service local a répondu '+response.status+'.');
    error.http=response.status;error.code=detail?.code;throw error;}
  return response;
}
async function api(path,body,standalone=false){
  const controller=new AbortController();if(!standalone)waiting.add(controller);
  const timer=setTimeout(()=>controller.abort(),path==='turn'||path==='voice'?90000:12000);
  try{const response=await request(path,body,controller.signal);return await response.json();}finally{clearTimeout(timer);waiting.delete(controller);}
}
function forgetLabel(){return info?.migration?'Supprimer mon empreinte de ce Mac':'Supprimer mon empreinte de Basira';}
function privacyCopy(migration=info?.migration===true){
  const usage='Basira conserve le texte échangé. DeepSeek Flash reçoit le texte du tour et, après reconnaissance, les souvenirs pertinents.';
  const intro=migration?'Votre empreinte actuelle est sur ce Mac. Avec votre accord, un nouvel extrait reconnu sur ce Mac permet d’inscrire votre voix auprès de la même mémoire Basira. L’ancienne empreinte locale est ensuite supprimée.':'Avec votre accord, Basira conserve votre empreinte vocale et compare de courts extraits lors des rappels.';
  el('voice-data').textContent=intro+' '+usage+(info?.voix?.provider==='cartesia'?' Cartesia reçoit le texte des réponses de Luma pour générer la voix. Votre microphone ne lui est pas transmis.':'');
  const agree=migration?'J’autorise l’utilisation de mon microphone et le transfert de ma reconnaissance vocale vers la même mémoire Basira. Un nouvel extrait reconnu sur ce Mac est envoyé à Basira pour y inscrire mon empreinte. Mon ancienne empreinte locale sera supprimée.':'J’autorise l’utilisation de mon microphone et l’envoi de courts extraits de ma voix à Basira pour créer mon empreinte et me reconnaître lors des rappels.';
  el('consent-copy').textContent=agree+' Je peux supprimer mon empreinte de Basira. '+usage;
  el('forget-info').textContent=(migration?'Confirmez pour supprimer l’empreinte de ce Mac. Si une inscription est déjà engagée chez Basira, elle sera également retirée. ':'Confirmez pour supprimer votre empreinte de Basira. ')+'La copie locale de la conversation sera effacée. Le lien avec les souvenirs est coupé. Leur historique demeure dans Basira.';
  if(!purgeConfirm)el('forget').textContent=forgetLabel();
}
async function refresh(){
  try{info=await api('status',undefined,true);privacyCopy();showOverlap(info.overlap);
    el('model').textContent=(info.modele?.ok?'Prêt':'Indisponible')+(info.modele?.modele?' · '+info.modele.modele:'');
    el('tts').textContent=info.voix?.provider==='cartesia'?'Cartesia · streaming':'Kokoro · local';
    el('tts').title=info.voix?.detail||'';
    el('memory').textContent=info.memoire?.ok?'Prête':'Indisponible'; el('memory').title=info.memoire?.detail||'';
    el('model').title=info.modele?.detail||''; el('identity').textContent=info.migration?'Sur ce Mac · transfert à confirmer':info.enrolled?'Enregistrée chez Basira':(info.can_forget?'Enregistrement à reprendre':'Aucune');
    el('system').classList.toggle('ready',!!info.can_start);el('system-label').textContent=info.can_start?'Services prêts':'Services à vérifier';
    if(state==='idle'||state==='unavailable')paint(info.can_start?'idle':'unavailable',info.can_start?'Faites sonner la ligne pour recevoir l’appel de Luma.':'Ouvrez les détails des services pour vérifier leur disponibilité.');
    return info;
  }catch{info=null;el('system').classList.remove('ready');el('system-label').textContent='Hors connexion';
    if(state==='idle'||state==='unavailable')paint('unavailable','Le serveur local ne répond pas.');return null;}
}
function unlock(){
  const AudioCtor=window.AudioContext||window.webkitAudioContext;
  if(!AudioCtor)throw new Error('Ce navigateur ne prend pas en charge l’audio local.');
  if(!audioCtx||audioCtx.state==='closed'){
    audioCtx=new AudioCtor();outputBus=audioCtx.createGain();outputBus.connect(audioCtx.destination);
    audioCtx.addEventListener('statechange',()=>{if(answerReady){soundBlocked=audioCtx.state!=='running';paintMedia();if(!soundBlocked)deliverGreeting();}});
  }
  return audioCtx.resume().then(()=>audioCtx.state==='running',()=>false);
}
function chirp(){
  if(!audioCtx||audioCtx.state!=='running')return;
  for(const offset of [0,.27])for(const hz of [440,554]){
    const osc=audioCtx.createOscillator(),gain=audioCtx.createGain(),t=audioCtx.currentTime+offset;
    osc.type='sine';osc.frequency.value=hz;gain.gain.setValueAtTime(0.0001,t);gain.gain.exponentialRampToValueAtTime(.041,t+.025);
    gain.gain.exponentialRampToValueAtTime(.0001,t+.18);osc.connect(gain);gain.connect(outputBus);
    osc.start(t);osc.stop(t+.2);ringVoices.push(osc);osc.onended=()=>{ringVoices=ringVoices.filter(x=>x!==osc);osc.disconnect();gain.disconnect();};
  }
}
function startRing(){stopRing();chirp();ringTimer=setInterval(chirp,1850);}
function stopRing(){clearInterval(ringTimer);ringTimer=null;for(const o of ringVoices){try{o.stop();}catch{}}ringVoices=[];}
let generation=0, work=null, speaker=null, outputBus=null, mix=null, echo=null, permissionNeeded=false;
let answerReady=false, answering=false, silenceTimer=null, contactName='', identity='pending';
function current(stamp,version){return active(stamp)&&version===generation;}
function stopSpeech(){
  if(!speaker)return;
  const s=speaker;speaker=null;s.ctl.abort();
  for(const node of s.sources){try{node.stop();}catch{}node.disconnect();}
  s.finish?.();
}
const heardWaits=[];
async function finishWaitingVoice(){
  const s=speaker;if(!s?.waiting)return;
  if(!s.source){stopSpeech();return;}
  const now=audioCtx.currentTime;
  s.level.gain.cancelScheduledValues(now);s.level.gain.setValueAtTime(s.level.gain.value,now);
  s.level.gain.linearRampToValueAtTime(0,now+.045);
  try{s.source.stop(now+.045);}catch{}
  // Une suspension de l’AudioContext ne doit pas retarder la vraie réponse.
  let timer;
  await Promise.race([s.done,new Promise(resolve=>{timer=setTimeout(resolve,70);})]);
  clearTimeout(timer);if(speaker===s)stopSpeech();
}
function speechParts(text){
  if(text.length<80||!Intl.Segmenter)return [text];
  const sentences=new Intl.Segmenter('fr',{granularity:'sentence'});
  for(const part of sentences.segment(text)){
    let end=part.index+part.segment.length;
    // ICU sépare parfois un guillemet français de sa ponctuation par une espace insécable.
    const closers=text.slice(end).match(/^[\s»”’"')\]]+/u);
    if(closers)end+=closers[0].length;
    const head=text.slice(0,end).trimEnd(),tail=text.slice(end).trimStart();
    if(!tail||!/[.!?…][\s»”’"')\]]*$/u.test(head))continue;
    if(/(?:^|[^\p{L}])(?:m|mm|mme|mmes|mlle|mlles|dr|dre|pr|st|ste|n°|p\.\s*ex|[A-ZÀ-ÖØ-Þ])\.$/iu.test(head))continue;
    if(head.lastIndexOf('«')>head.lastIndexOf('»')||/^\p{Ll}/u.test(tail))continue;
    return [head,tail];
  }
  return [text];
}
async function voiceBuffer(text,ton,signal){
  // Une panne passagère de la voix locale ne rejoue pas le début d’une phrase déjà entendue.
  for(let attempt=0; ;attempt++){
    try{
      const response=await request('say',{text,ton,call_id:call,turn_id:work?.id||null},signal);
      return await audioCtx.decodeAudioData(await response.arrayBuffer());
    }catch(e){
      if(signal.aborted||attempt||e.http<500)throw e;
    }
  }
}
function prepareVoice(text,ton,signal){
  // Start the next sentence immediately, but only read it when its turn arrives.
  // Fetch/HTTP backpressure bounds audio awaiting playback.
  return (info?.voix?.streaming
    ?request('say/stream',{text,ton,call_id:call,turn_id:work?.id||null},signal).then(response=>({response}))
    :voiceBuffer(text,ton,signal).then(buffer=>({buffer}))).catch(error=>({error}));
}
async function* voiceChunks(prepared,signal){
  const {buffer,response,error}=await prepared;
  if(error)throw error;
  if(buffer){if(!signal.aborted)yield buffer;return;}
  if(response.headers.get('X-Audio-Protocol')!=='pcm16le-framed'||response.headers.get('X-Audio-Sample-Rate')!=='24000')throw Error('Format audio inattendu.');
  const reader=response.body.getReader();let pending=new Uint8Array(0),complete=false,total=0;
  try{
    while(!signal.aborted){
      const {done,value}=await reader.read();if(done)break;
      total+=value.length;if(total>34*1024*1024)throw Error('Flux audio trop long.');
      const data=new Uint8Array(pending.length+value.length);data.set(pending);data.set(value,pending.length);pending=data;
      while(pending.length>=4){
        const n=new DataView(pending.buffer,pending.byteOffset,4).getUint32(0);
        if(n===0xffffffff)throw Error('La fin du flux vocal n’a pas abouti.');
        if(n===0){if(pending.length!==4)throw Error('Fin audio invalide.');complete=true;return;}
        if(n>65536||n%2)throw Error('Fragment audio invalide.');
        if(pending.length<4+n)break;
        const audio=audioCtx.createBuffer(1,n/2,24000),samples=audio.getChannelData(0);
        const view=new DataView(pending.buffer,pending.byteOffset+4,n);
        for(let i=0;i<samples.length;i++)samples[i]=view.getInt16(i*2,true)/32768;
        pending=pending.slice(4+n);
        if(signal.aborted)return;
        yield audio;
      }
    }
    if(!signal.aborted&&!complete)throw Error('Le flux vocal a été interrompu.');
  }finally{await reader.cancel().catch(()=>{});}
}
async function playVoice(prepared,s,earliest,live,onFirst){
  let clip=null;
  try{
  for await(const buffer of voiceChunks(prepared,s.ctl.signal)){
    if(!live()||s.ctl.signal.aborted)break;
    // A small initial reserve absorbs packet jitter; later buffers share one timeline.
    const when=clip?.end||Math.max(earliest||0,audioCtx.currentTime+(info?.voix?.streaming ? .08 : 0));
    clip=queueVoice(s,buffer,when);
    if(onFirst){onFirst(Math.max(0,clip.end-buffer.duration-audioCtx.currentTime)*1000);onFirst=null;}
  }
  return clip;
  }catch(e){
    // A failed stream must not leave scheduled audio playing after the UI resumes listening.
    for(const node of s.sources){try{node.stop();}catch{}node.disconnect();}
    s.finish?.();throw e;
  }
}
function queueVoice(s,buffer,earliest){
  const source=audioCtx.createBufferSource();
  source.buffer=buffer;s.sources.add(source);s.source=source;
  if(s.waiting){if(!s.level){s.level=audioCtx.createGain();s.level.connect(outputBus);}source.connect(s.level);}
  else source.connect(outputBus);
  const when=Math.max(audioCtx.currentTime,earliest),end=when+buffer.duration;
  const finished=new Promise(resolve=>{
    source.onended=()=>{s.sources.delete(source);source.disconnect();resolve(!s.ctl.signal.aborted&&audioCtx.currentTime+.008>=end);};
  });
  source.start(when);
  return {end,finished};
}
async function say(text,stamp,version,ton='chaleureux',isWait=false,segmentId=null,row=null){
  if(!text||!current(stamp,version))return;
  stopSpeech();
  const s={ctl:new AbortController(),source:null,sources:new Set(),finish:null,level:null,waiting:isWait};speaker=s;
  s.done=new Promise(resolve=>{s.finish=resolve;});
  const style=typeof ton==='string'&&ton.trim()?ton:'chaleureux';
  const parts=isWait?[text]:speechParts(text);
  const live=()=>speaker===s&&current(stamp,version);
  const timer=setTimeout(()=>s.ctl.abort(),60000);
  let clip;
  try{
    const prepared=parts.map(part=>prepareVoice(part,style,s.ctl.signal));
    for(const part of prepared){
      if(!live())return;
      clip=await playVoice(part,s,clip?.end||0,live)||clip;
    }
    heardSegment(segmentId,call,clip,s.ctl,row);
    if(isWait&&clip){heardWaits.push(text.toLocaleLowerCase('fr'));if(heardWaits.length>2)heardWaits.shift();}
  }catch{
    if(live()&&!isWait)note('Ligne',clip?'La fin de la réponse n’a pas pu être lue.':'La lecture audio a échoué. La réponse est affichée.');
  }
  finally{
    clearTimeout(timer);
    if(clip&&live())await Promise.race([clip.finished,s.done]);
    s.finish();s.level?.disconnect();if(speaker===s)speaker=null;
  }
}
async function speakLine(text,stamp,version,ton='chaleureux',segmentId=null){
  if(!text||!current(stamp,version))return;
  paint('speaking','Vous pouvez prendre la parole.');const row=note('Luma',text);await say(text,stamp,version,ton,false,segmentId,row);
}
function releaseMic(){
  if(take?.ducked)setDuck(take,false);
  if(take?.ws)take.ws.close();
  take=null;
  if(node){if(node.port)node.port.onmessage=null;else node.onaudioprocess=null;node.disconnect();node=null;}
  if(input){input.disconnect();input=null;}
  if(mix){try{outputBus.disconnect(mix);}catch{}mix.disconnect();mix=null;}
  if(mute){mute.disconnect();mute=null;}
  if(stream){stream.getTracks().forEach(t=>t.stop());stream=null;}
  echo=null;
}
// Référence numérique du haut-parleur et microphone échantillonnés dans le même quantum.
// La recherche de retard traite le résidu qui subsiste après l’AEC du périphérique.
class EchoGuard{
  constructor(rate){
    this.step=Math.max(1,Math.round(rate/3500));this.lag=Math.ceil(rate*.55/this.step);
    this.ref=new Float32Array(Math.ceil(rate*.62)+1024);
    this.pos=0;this.tail=0;this.paths=[];
  }
  clean(mic,ref){
    const n=mic.length, size=this.ref.length,k=this.step, start=this.pos;
    let far=0,energy=0;
    for(let i=0;i<n;i++){const f=ref[i]||0;this.ref[(start+i)%size]=f;far+=f*f;energy+=mic[i]*mic[i];}
    this.pos+=n;this.tail=far>1e-7?size:Math.max(0,this.tail-n);
    if(!this.tail||energy<1e-8)return mic;
    const count=Math.floor(n/k),history=new Float32Array(this.lag+count);
    for(let i=0;i<history.length;i++){
      const at=start+(i-this.lag)*k;
      for(let j=0;j<k;j++)if(at+j>=0)history[i]+=this.ref[(at+j)%size];
    }
    const direct=this.subtract(mic,energy,history,start,.12);
    if(!direct)return mic;
    if(direct.remaining<energy*(direct.trusted?0.48:0.3))return new Float32Array(n);
    if(direct.remaining>energy*.81)return direct.samples;
    // Une paroi ajoute souvent une seconde copie retardée de la même source.
    const reflected=this.subtract(direct.samples,direct.remaining,history,start,.48);
    if(reflected&&reflected.remaining<energy*(direct.trusted||reflected.trusted?0.48:0.3))return new Float32Array(n);
    return reflected?.samples||direct.samples;
  }
  subtract(mic,energy,history,start,minimum){
    const n=mic.length,size=this.ref.length,k=this.step,count=Math.floor(n/k),near=new Float32Array(count);
    for(let i=0;i<count;i++)for(let j=0;j<k;j++)near[i]+=mic[i*k+j];
    let best=0,coarse=0;
    for(let delay=0;delay<=this.lag;delay++){
      let ab=0,bb=0;const offset=this.lag-delay;
      for(let i=0;i<count;i++){const b=history[offset+i];ab+=near[i]*b;bb+=b*b;}
      const score=ab*ab/(bb+1e-10);if(score>best){best=score;coarse=delay*k;}
    }
    let gain=0,d=0,weight=0;
    // Le trajet physique reste stable entre blocs, même pendant les consonnes.
    const candidates=new Set();
    for(let i=-k;i<=k;i++)if(coarse+i>=0)candidates.add(coarse+i);
    for(const path of this.paths)for(let i=-2;i<=2;i++)if(path.delay+i>=0)candidates.add(path.delay+i);
    for(const delay of candidates){
      let ab=0,bb=0;
      for(let i=0;i<n;i++){const index=start+i-delay;const v=index<0?0:this.ref[index%size];ab+=mic[i]*v;bb+=v*v;}
      const score=ab*ab/(bb+1e-10);if(score>weight){weight=score;d=delay;gain=ab/(bb+1e-10);}
    }
    if(weight<energy*minimum||Math.abs(gain)>3)return null;
    let path=this.paths.find(p=>Math.abs(p.delay-d)<=2);
    const trusted=!!path&&path.score>=2&&Math.abs(path.gain-gain)<=Math.max(.14,Math.abs(path.gain)*.65);
    if(weight>energy*.52){
      if(!path){path={delay:d,score:0,gain};this.paths.push(path);}
      for(const other of this.paths)other.score*=.98;
      path.delay=d;path.gain=.85*path.gain+.15*gain;path.score=Math.min(18,path.score+1);
      this.paths.sort((a,b)=>b.score-a.score);this.paths.length=Math.min(6,this.paths.length);
    }
    const out=new Float32Array(n);
    if(weight>energy*.93)return {samples:out,remaining:0,trusted};
    for(let i=0;i<n;i++){const index=start+i-d;out[i]=mic[i]-gain*(index<0?0:this.ref[index%size]);}
    return {samples:out,remaining:Math.max(0,energy-weight),trusted};
  }
}
let micStage='idle',micMessage='',micAttempt=null,permissionPrompt=null,micTimer=null;
let soundAttempt=0,soundBlocked=false,queuedGreeting=null;
function paintMedia(){
  const live=!!call&&answerReady,blocked=live&&soundBlocked&&audioCtx?.state!=='running';
  const microphone=live&&['blocked','stalled','muted'].includes(micStage);
  const message=[];
  if(blocked)message.push('Le son de cet onglet est suspendu. Appuyez sur Activer le son.');
  if(live&&micMessage)message.push(micMessage);
  el('media-status').textContent=message.join(' ');
  el('media-status').hidden=!message.length;
  el('mic-action').hidden=!microphone;
  el('audio-action').hidden=!blocked;
}
function dropInput(){
  take=null;
  if(input){input.disconnect();input=null;}
  if(stream){stream.getTracks().forEach(t=>t.stop());stream=null;}
}
function clearPickup(){
  micAttempt=null;clearTimeout(micTimer);micStage='idle';micMessage='';
  soundAttempt++;soundBlocked=false;queuedGreeting=null;paintMedia();
}
function refreshSound(stamp){
  const attempt=++soundAttempt;soundBlocked=false;
  const update=()=>{
    if(attempt!==soundAttempt||!active(stamp))return;
    soundBlocked=audioCtx?.state!=='running';paintMedia();
    if(!soundBlocked)deliverGreeting();
  };
  const timer=setTimeout(update,1400);
  try{unlock().then(()=>{clearTimeout(timer);update();});}
  catch{clearTimeout(timer);soundBlocked=true;paintMedia();}
}
function activateMic(stamp){
  if(!active(stamp)||micStage==='ready')return;
  if(micAttempt){
    if(micStage==='stalled'){micMessage='La demande est toujours ouverte. Autorisez le microphone dans les réglages du site.';paintMedia();}
    return;
  }
  const attempt={stamp};micAttempt=attempt;micStage='pending';micMessage='En attente de l’autorisation du microphone.';paintMedia();
  const valid=()=>active(stamp)&&micAttempt===attempt;
  clearTimeout(micTimer);
  micTimer=setTimeout(()=>{
    if(valid()){micStage='stalled';micMessage='Micro en attente. Vérifiez la demande d’autorisation de cet onglet.';paintMedia();}
  },4000);
  getMic(stamp,attempt).then(got=>{
    if(!got||!valid())return;
    const track=got.getAudioTracks()[0];
    const sync=()=>{
      if(!active(stamp)||got!==stream)return;
      micStage=track.readyState!=='live'?'blocked':track.muted?'muted':'ready';
      micMessage=micStage==='ready'?'':'Le microphone est silencieux ou indisponible. Vérifiez le périphérique puis appuyez sur Activer le micro.';
      if(micStage==='ready'){arm(stamp);if(answerReady&&state==='muted')listen(stamp);}
      else if(answerReady&&state==='listening')listen(stamp);
      paintMedia();
    };
    for(const name of ['mute','unmute','ended'])track.addEventListener(name,sync);
    sync();
  },e=>{
    if(!valid())return;
    micStage='blocked';
    micMessage=e.name==='NotAllowedError'?'Micro bloqué. Vérifiez l’accès de ce site et l’autorisation Microphone de l’application dans les réglages du Mac.':errText(e);
    if(e.name==='NotAllowedError'&&navigator.permissions?.query){
      const initial=micMessage;
      navigator.permissions.query({name:'microphone'}).then(p=>{
        if(p.state==='granted'&&active(stamp)&&micStage==='blocked'&&micMessage===initial){
          micMessage='Le site autorise déjà le micro. Vérifiez l’autorisation Microphone de l’application dans les réglages du Mac.';paintMedia();
        }
      }).catch(()=>{});
    }
    if(answerReady&&state==='listening')listen(stamp);
    paintMedia();
  }).finally(()=>{if(valid()){clearTimeout(micTimer);micAttempt=null;}});
}
async function getMic(stamp,attempt){
  if(!navigator.mediaDevices?.getUserMedia)throw new Error('Ouvrez la page sur localhost ou HTTPS pour autoriser le microphone.');
  // Un prompt natif peut rester ouvert après raccrochage. Seul le dernier
  // geste autorisé peut prendre le flux, même si le navigateur répond tard.
  let prompt=permissionPrompt;
  if(!prompt){
    prompt={owner:null};
    prompt.promise=navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true,autoGainControl:false}})
      .finally(()=>{if(permissionPrompt===prompt)permissionPrompt=null;});
    permissionPrompt=prompt;
  }
  prompt.owner=attempt;
  const got=await prompt.promise;
  if(prompt.owner!==attempt)return null;
  const valid=()=>active(stamp)&&micAttempt===attempt;
  if(!valid()){got.getTracks().forEach(t=>t.stop());return null;}
  try{
    await prepareAudio(stamp);
    if(!valid()){got.getTracks().forEach(t=>t.stop());return null;}
    if(got.getAudioTracks()[0]?.readyState!=='live')throw new Error('Aucun microphone actif. Vérifiez le périphérique puis réessayez.');
    dropInput();
    const src=audioCtx.createMediaStreamSource(got);
    stream=got;input=src;src.connect(mix,0,0);return got;
  }catch(e){got.getTracks().forEach(t=>t.stop());throw e;}
}
async function prepareAudio(stamp){
  if(node)return;
  const zero=audioCtx.createGain();zero.gain.value=0;
  const merge=audioCtx.createChannelMerger(2);let processor;
  try{
    if(!audioCtx.audioWorklet)throw new Error();
    if(!getMic.registered){
      const body=`class Capture extends AudioWorkletProcessor{
        constructor(){super();this.m=new Float32Array(512);this.r=new Float32Array(512);this.i=0;}
        process(inputs){const channels=inputs[0],m=channels[0],r=channels[1];if(!m)return true;
          for(let j=0;j<m.length;j++){this.m[this.i]=m[j];this.r[this.i++]=r?r[j]:0;
            if(this.i===512){this.port.postMessage([this.m,this.r],[this.m.buffer,this.r.buffer]);this.m=new Float32Array(512);this.r=new Float32Array(512);this.i=0;}}
          return true;}}registerProcessor('luma-duplex',Capture);`;
      const url=URL.createObjectURL(new Blob([body],{type:'text/javascript'}));
      try{await audioCtx.audioWorklet.addModule(url);getMic.registered=true;}finally{URL.revokeObjectURL(url);}
    }
    processor=new AudioWorkletNode(audioCtx,'luma-duplex',{channelCount:2,channelCountMode:'explicit',channelInterpretation:'discrete'});
    processor.port.onmessage=e=>onSound(e.data[0],e.data[1]);
  }catch{
    processor=audioCtx.createScriptProcessor(1024,2,1);
    processor.onaudioprocess=e=>onSound(new Float32Array(e.inputBuffer.getChannelData(0)),new Float32Array(e.inputBuffer.getChannelData(1)));
  }
  if(!active(stamp)){processor.disconnect();return;}
  node=processor;mute=zero;mix=merge;echo=new EchoGuard(audioCtx.sampleRate);
  outputBus.connect(merge,0,1);merge.connect(node);node.connect(zero);zero.connect(audioCtx.destination);
}
function arm(stamp){
  if(!stream?.active||!active(stamp))return;
  if(take?.ducked)setDuck(take,false);
  take={id:crypto.randomUUID(),ws:null,wsSent:0,stamp,rate:audioCtx.sampleRate,pre:[],chunks:[],n:0,voice:0,sil:0,longestPause:0,noise:.0018,onset:0,onsetGap:0,started:false,confirmed:false,ducked:false,shapeVotes:0,draw:0,interruption:false};
}
function listen(stamp,message){
  if(!active(stamp))return;
  if(!stream?.active||!node||micStage!=='ready'){paint('muted','Vous pouvez écouter Luma. Activez le microphone pour lui répondre.');return;}
  if(!take)arm(stamp);
  paint('listening',message||'Je vous écoute.');
}
function interrupt(t){
  clearTimeout(silenceTimer);silenceTimer=null;
  const interrupted=!!(work||speaker||state==='speaking');
  if(interrupted){
    t.interruption=true;generation++;
    if(t.firstVoice)sendMetric('barge_in_ms',performance.now()-t.firstVoice);
    const old=work;work=null;stopSpeech();
    if(old){old.ctl.abort();api('interrupt',{call_id:call,turn_id:old.id},true).catch(()=>{});}
    else api('interrupt',{call_id:call,turn_id:'greeting'},true).catch(()=>{});
  }
  if(answerReady)paint('listening','Je vous entends.');
}
function onSound(mic,ref){
  if(!echo)return;
  const chunk=echo.clean(mic,ref);
  const t=take;if(!t||!active(t.stamp))return;
  let power=0;for(const v of chunk)power+=v*v;
  const rms=Math.sqrt(power/chunk.length),dt=chunk.length/t.rate;
  const level=Math.min(1,rms*15),now=performance.now();
  if(now-t.draw>65){t.draw=now;[...el('meter').children].forEach((b,i)=>{b.style.transform='scaleY('+(.25+level*(1.3+Math.sin(i*1.9+now/130)*.65))+')';});}
  const voiced=rms>Math.max(.006,Math.min(.026,t.noise*2.9));
  if(!t.started){
    if(voiced){if(!t.firstVoice)t.firstVoice=performance.now();t.onset+=dt;t.onsetGap=0;}else{
      t.noise=t.noise*.98+rms*.02;t.onsetGap=(t.onsetGap||0)+dt;
      if(t.onsetGap>0.022){t.onset=0;t.firstVoice=null;t.firstPitch=null;t.shapeVotes=0;}
    }
    t.pre.push(chunk);if(t.pre.length>Math.ceil(.27/dt))t.pre.shift();
    if(voiced&&t.onset>.025)observeSpeech(t,chunk,dt);
    if(t.onset<.065)return;
    t.started=true;t.chunks=t.pre;t.pre=[];t.n=t.chunks.reduce((sum,c)=>sum+c.length,0);t.voice=t.onset;
  }else{
    t.chunks.push(chunk);t.n+=chunk.length;
    if(voiced){
      if(t.confirmed&&t.sil>=.12)t.longestPause=Math.max(t.longestPause,t.sil);
      t.voice+=dt;t.sil=0;if(!t.confirmed)observeSpeech(t,chunk,dt);
    }else t.sil+=dt;
  }
  if(!t.confirmed){
    const audible=!!speaker?.source;
    if(audible&&t.shapeVotes>=.025&&!t.ducked)setDuck(t,true);
    const required=(work&&!audible)?0.20:0.135;
    if(t.voice>=required&&t.shapeVotes>=.025){
      t.confirmed=true;setDuck(t,false);interrupt(t);openAudioStream(t);
    }else if(t.sil>=.09||t.n/t.rate>=18){
      arm(t.stamp);return;
    }
  }
  // Un début bref peut précéder la suite d'une phrase. Quand la parole est
  // installée, conserver une marge au-delà des pauses déjà observées du tour.
  if(t.confirmed)pumpAudio(t);
  const hesitant=/\b(euh|hmm|hum|attends?|alors|donc)\s*[,.…]?$/i.test(t.partial||'');
  const endPause=hesitant?1.05:t.voice<.42?0.60:Math.max(.48,Math.min(.90,t.longestPause+.20));
  if(voiced)lastHumanAudio=performance.now();
  if(t.confirmed&&answerReady){
    if(t.sil>=endPause)finishClip();
    else if(info?.overlap?.enabled&&t.n/t.rate>=8)ingestClip();
    else if(t.n/t.rate>=18)finishClip();
  }
}
function setDuck(t,enabled){
  if(!!t.ducked===enabled)return;
  t.ducked=enabled;
  const gain=outputBus.gain,now=audioCtx.currentTime;
  gain.cancelScheduledValues(now);gain.setValueAtTime(gain.value,now);
  gain.linearRampToValueAtTime(enabled?0.20:1,now+.018);
}
function observeSpeech(t,chunk,dt){
  // Un ventilateur tonal vérifie y[n]+y[n-2k] = a*y[n-k]. Une voyelle
  // harmonique ou un changement de hauteur cesse de vérifier ce modèle.
  const k=8;let mid=0,pair=0,both=0;
  for(let i=2*k;i<chunk.length;i++){
    const y=chunk[i-k],z=chunk[i]+chunk[i-2*k];
    mid+=y*y;pair+=z*z;both+=y*z;
  }
  if(mid<1e-8)return;
  const a=both/mid,pitch=Math.acos(Math.max(-1,Math.min(1,a/2)))*t.rate/(2*Math.PI*k);
  t.firstPitch??=pitch;
  const changed=Math.abs(pitch-t.firstPitch)>Math.max(75,.23*t.firstPitch);
  if(changed||(pair-both*a)/mid>.002)t.shapeVotes+=dt;
}
function pcmBytes(t){
  const raw=new Float32Array(t.n);let index=0;for(const part of t.chunks){raw.set(part,index);index+=part.length;}
  const ratio=t.rate/16000,n=Math.floor(raw.length/ratio),bytes=new Uint8Array(n*2),view=new DataView(bytes.buffer);
  for(let i=0;i<n;i++){
    const lo=Math.floor(i*ratio),hi=Math.min(raw.length,Math.max(lo+1,Math.floor((i+1)*ratio)));
    let sum=0;for(let k=lo;k<hi;k++)sum+=raw[k];const x=Math.max(-1,Math.min(1,sum/(hi-lo)));
    view.setInt16(2*i,Math.round(x*(x<0?32768:32767)),true);
  }
  return bytes;
}
function pcm64(t){const bytes=pcmBytes(t);let str='';for(let i=0;i<bytes.length;i+=8192)str+=String.fromCharCode(...bytes.subarray(i,i+8192));return btoa(str);}

function sendMetric(name,ms){if(call)api('metrics',{call_id:call,name,ms},true).catch(()=>{});}
function openAudioStream(t){
  if(!active(t.stamp))return;
  paintSpeakerHint({});
  const ws=new WebSocket('ws://'+location.host+'/api/audio');t.ws=ws;
  ws.onopen=()=>{
    if(!active(t.stamp)||(take!==t&&work?.id!==t.id)){ws.close();return;}
    ws.send(JSON.stringify({call_id:call,turn_id:t.id}));pumpAudio(t);
  };
  ws.onmessage=e=>{
    if(!active(t.stamp))return;
    const row=JSON.parse(e.data);
    if(row.type==='speaker_progress'){
      if(!row.call_id||row.call_id===call)paintVoiceProgress(row.items);
      return;
    }
    if(row.type==='speaker_hint'){
      if(row.turn_id===t.id&&!t.speakerFinal&&(take===t||work?.id===t.id))paintSpeakerHint(row);
      return;
    }
    if(row.type==='transcript'){
      t.partial=row.text;
      if(take===t||work?.id===t.id)el('partial').textContent=row.text;
    }
  };
  ws.onerror=()=>{}; // The file transcription endpoint remains a real fallback.
}
function pumpAudio(t){
  if(t.ws?.readyState!==WebSocket.OPEN)return;
  if(t.ws.bufferedAmount>128000){t.ws.close();return;}
  const fresh=t.chunks.slice(t.wsSent);if(!fresh.length)return;
  const n=fresh.reduce((v,c)=>v+c.length,0);
  t.ws.send(pcmBytes({chunks:fresh,n,rate:t.rate}));t.wsSent=t.chunks.length;
}
let supervisorBusy=false;
async function supervision(){
  if(supervisorBusy||document.hidden)return;supervisorBusy=true;
  try{
    const r=await api('supervision',undefined,true);
    if(!r.call||r.call.id===call)paintVoiceProgress(r.voice_progress||r.live_speakers?.progress||[]);
    if(!r.call||r.call.id===call)paintCallThreads(r.call_threads,r.call_memory);
    if(!r.call||r.call.id===call)paintDossiers(r.call_dossiers,r.dossier_state);
    showOverlap(r.overlap);
    if(call&&r.call?.id===call){
      updateConversationSpeaker(r);paintIdentity();
      for(const update of r.speaker_updates||[]){
        const row=el('transcript').querySelector('[data-turn-id="'+CSS.escape(update.turn_id)+'"]');
        if(row&&update.verified===true&&update.source==='native_full_utterance'){
          labelSpeaker(row,update.name,true);row.title='Attribution confirmée ensuite pour cet extrait complet ; le dossier actif n’a pas été modifié.';
        }else if(row&&update.verified===false&&update.source==='local_full_utterance'&&update.recognition==='local_guest'){
          labelSpeaker(row,update.name,false,'local_guest');row.title='Voix invitée retrouvée pour cet extrait complet, uniquement dans cet appel ; aucun dossier privé ouvert.';
        }else if(row&&update.verified===false&&update.source==='conversation_continuity'&&update.recognition==='continuity_pending'){
          labelSpeaker(row,update.name,false,'continuity_pending');row.title='Parole rattachée provisoirement au fil de cet interlocuteur ; confirmation vocale distincte.';
        }else if(row&&update.verified===false&&update.source==='stable_guest_name'&&update.speaker_id?.startsWith('speaker_live_')){
          labelSpeaker(row,update.name,false,'separated_audio');row.title='Nom déclaré associé à cette référence temporaire ; attribution provisoire dans cet appel.';
        }
      }
    }
    const metrics=r.metrics||{}, format=(x)=>x?Math.round(x.p50)+' / '+Math.round(x.p95)+' / '+Math.round(x.p99)+' ms':'Aucune mesure';
    el('metric-first').textContent=format(metrics.speech_end_to_first_sound_ms);
    el('metric-stop').textContent=format(metrics.barge_in_ms);
    el('metric-recall').textContent=format(metrics.recall_ms);
    el('metric-tokens').textContent=(r.usage?.prompt_tokens||0)+' entrée · '+(r.usage?.completion_tokens||0)+' sortie';
    el('metric-writes').textContent=[['queued','en file'],['accepted','reçus'],['confirmed','confirmés'],['failed','en échec']].map(([k,v])=>(r.writes?.[k]||0)+' '+v).join(' · ');
    const followed=r.call?.id===call?conversationSpeaker:null;
    el('supervisor-state').textContent=r.call?r.call.phase+' · '+(followed?followed.label+' · suivi'+(followed.confirmation_pending?' à confirmer':''):r.call.identity)+' · '+(r.call.language==='en'?'anglais':'français'):'Ligne au repos';
    const worlds=el('speaker-worlds');worlds.replaceChildren();
    const voices=r.call?.speakers||[];
    if(!voices.length){const li=document.createElement('li');li.textContent='Aucun interlocuteur actif.';worlds.append(li);}
    for(const voice of voices){const li=document.createElement('li');
      li.textContent=(voice.active?'● ':'○ ')+(voice.declared_name||'Voix non nommée')+' · '+(voice.persistent?'profil Basira inscrit':'contexte temporaire de cet appel');
      if(!voice.persistent&&typeof voice.voice_ready==='boolean')li.textContent+=voice.voice_ready?' · référence vocale prête ('+voice.reference_count+')':' · référence vocale en cours';
      worlds.append(li);}
    const tracking=r.voice_tracking||{},matches=el('voice-matches');matches.replaceChildren();
    const timeLabel=name=>Number.isFinite(r.metrics?.[name]?.p50)?Math.round(r.metrics[name].p50)+' ms':'—';
    el('metric-memory-wait').textContent=timeLabel('memory_wait_ms')+' / '+timeLabel('memory_backend_ms');
    el('metric-sentence').textContent=timeLabel('llm_first_sentence_ms');
    el('metric-context').textContent=(r.call_context?.user_events||0)+' paroles · '+(r.call_context?.played_events||0)+' réponses lues';
    const monitor=r.conversation_monitor||{};
    const modes={single:'Une voix suivie · surveillance légère',multiple:'Plusieurs voix détectées',switching:'Changement de voix ou relais à vérifier',discovering:'Interlocuteur en cours de repérage'};
    el('metric-listening-mode').textContent=r.call?(modes[monitor.mode]||'À confirmer')+(monitor.participant_count?' · '+monitor.participant_count+' voix observée(s)':''):'Ligne au repos';
    const trace=el('call-trace');trace.replaceChildren();
    for(const ev of (r.trace||[]).slice(-24).reverse()){
      const li=document.createElement('li'),at=document.createElement('time'),stage=document.createElement('strong'),detail=document.createElement('span');
      at.textContent=new Date(ev.at_ms).toLocaleTimeString('fr-FR');stage.textContent=ev.stage||ev.type;
      detail.textContent=[Number.isFinite(ev.ms)?Math.round(ev.ms)+' ms':'',ev.speaker_id||'',ev.reason||ev.status||ev.decision||'',Number.isFinite(ev.best_score)?'ressemblance '+ev.best_score.toFixed(3):'',Number.isFinite(ev.reference_count)?ev.reference_count+' référence(s)':'',ev.cache_hit===true?'cache disponible':''].filter(Boolean).join(' · ');
      li.append(at,stage,detail);trace.append(li);
    }
    const download=el('trace-download');download.hidden=!r.call?.id;
    if(r.call?.id){download.href='/api/trace?call_id='+encodeURIComponent(r.call.id);download.download='luma-call-trace.json';}
    const named=id=>voices.find(v=>v.speaker_id===id)?.declared_name||(id==='owner'?contactName||'Profil Basira':'Voix non nommée');
    const summary=tracking.candidate?'Voix la plus proche : '+named(tracking.candidate):tracking.at_ms?'Attribution incertaine':'Aucune parole à comparer.';
    el('voice-match-state').textContent=summary+(tracking.provisional?' · analyse en direct, provisoire':'')+(tracking.native_pending?' · comparaison Basira en cours':'');
    for(const row of tracking.candidates||[]){
      const li=document.createElement('li'),bar=document.createElement('progress'),label=document.createElement('span');
      const score=Math.max(0,Math.min(100,row.score*100));bar.max=100;bar.value=score;
      label.textContent=named(row.speaker_id)+' · '+score.toFixed(1)+' %'+(row.identity_conflict?' · identité déclarée en conflit':'');
      bar.setAttribute('aria-label',label.textContent);li.append(label,bar);matches.append(li);
    }
    const list=el('events');list.replaceChildren();
    for(const ev of (r.events||[]).slice(-35).reverse()){
      const li=document.createElement('li');
      const name=document.createElement('strong');name.textContent=ev.type;
      const detail=document.createElement('span');detail.textContent=ev.agent||ev.error||(ev.state?(ev.state+(Number.isFinite(ev.score)?' · similarité '+ev.score.toFixed(3):'')):null)||ev.name||ev.code||ev.text||(ev.sources?'sources : '+ev.sources.length:null)||ev.level||ev.turn_id?.slice(0,8)||'';
      const time=document.createElement('time');time.textContent=new Date(ev.at_ms).toLocaleTimeString('fr-FR');
      li.append(time,name,detail);
      if(ev.sources?.length){
        const sources=document.createElement('details'),summary=document.createElement('summary');summary.textContent='Voir les sources transmises au modèle';sources.append(summary);
        for(const source of ev.sources){const p=document.createElement('p');p.textContent=source.title||source.texte||source.text||source.id||'';sources.append(p);
          if(source.url?.startsWith('https://')){const a=document.createElement('a');a.textContent='Ouvrir la source';a.href=source.url;a.target='_blank';a.rel='noopener noreferrer';sources.append(a);}}
        li.append(sources);
      }
      list.append(li);
    }
  }catch{}finally{supervisorBusy=false;}
}
setInterval(supervision,1200);void supervision();
const captureJobs=new Set();let pendingCapturedReply=false,captureReplyTimer=null,captureResponding=false,lastHumanAudio=0;
function captureTail(stamp){
  clearTimeout(captureReplyTimer);
  captureReplyTimer=setTimeout(()=>{
    if(!active(stamp)||!pendingCapturedReply)return;
    if(take?.confirmed||performance.now()-lastHumanAudio<750){captureTail(stamp);return;}
    void respondToCaptured(stamp);
  },800);
}
function ingestClip(){
  const t=take;if(!t?.confirmed||!answerReady||!active(t.stamp))return false;
  const stamp=t.stamp,id=call,ctl=new AbortController();waiting.add(ctl);
  pumpAudio(t);if(t.ws?.readyState===WebSocket.OPEN)t.ws.send(JSON.stringify({type:'end'}));else t.ws?.close();
  const body={call_id:id,turn_id:t.id,audio:pcm64(t),interruption:false};
  arm(stamp);pendingCapturedReply=true;captureTail(stamp);
  const job=(async()=>{
    try{
      const response=await request('listen',body,ctl.signal),r=await response.json();
      if(!active(stamp)||call!==id)return;
      updateConversationSpeaker(r);paintIdentity();
      capturedRows(r.separated_transcripts);paintVoiceProgress(r.voice_progress||[]);
      if(r.overlap)showOverlap(r.overlap);
    }catch(error){if(error.name!=='AbortError'&&active(stamp))note('Ligne','Un extrait n’a pas pu être traité. Merci de reprendre ce passage.');}
    finally{waiting.delete(ctl);captureJobs.delete(job);}
  })();captureJobs.add(job);
  if(captureJobs.size>=9){releaseMic();paint('muted','Le traitement a pris du retard. Les extraits reçus restent en cours ; réactivez ensuite le microphone.');}
  return true;
}
async function respondToCaptured(stamp){
  if(captureResponding||work||!pendingCapturedReply||!active(stamp))return;
  captureResponding=true;
  const version=++generation,id=call,job={id:crypto.randomUUID(),ctl:new AbortController()};
  work=job;waiting.add(job.ctl);
  try{
    await Promise.allSettled([...captureJobs]);
    if(!current(stamp,version)||take?.confirmed){if(work===job)work=null;captureTail(stamp);return;}
    pendingCapturedReply=false;paint('processing','Luma reprend le fil…');
    const response=await request('respond',{call_id:id,turn_id:job.id},job.ctl.signal),r=await response.json();
    if(!current(stamp,version)||work!==job)return;
    work=null;identity=r.identity==='owner'?'owner':r.identity==='guest'?'guest':'pending';
    updateConversationSpeaker(r);
    currentSpeakerName=r.speaker_name||'';currentSpeakerKey=r.speaker_id||'';paintIdentity();
    if(r.say)await speakLine(r.say,stamp,version,r.ton,r.segment_id);
    if(current(stamp,version))listen(stamp);
  }catch(error){if(error.name!=='AbortError'&&current(stamp,version)){note('Ligne','Le fil est conservé, mais cette réponse n’a pas abouti.');listen(stamp);}}
  finally{captureResponding=false;waiting.delete(job.ctl);if(work===job)work=null;}
}
async function finishClip(){
  const t=take;if(!t||!answerReady)return;
  if(!t.confirmed){el('guide').textContent='À vous, je vous écoute.';return;}
  const stamp=t.stamp,id=call,version=++generation;
  pendingCapturedReply=false;clearTimeout(captureReplyTimer);
  const job={id:t.id,ctl:new AbortController()};work=job;
  const endedAt=performance.now()-t.sil*1000;
  pumpAudio(t);if(t.ws?.readyState===WebSocket.OPEN)t.ws.send(JSON.stringify({type:"end"}));else t.ws?.close();
  const body={call_id:id,audio:pcm64(t),turn_id:job.id,interruption:t.interruption};
  arm(stamp);paint('processing','Luma prépare sa réponse…');
  let polling=false,said=false,phase='',since=0,lastPoll=performance.now();
  const poll=async()=>{
    if(work!==job||polling||said)return;polling=true;
    try{
      const p=await api('progress?call_id='+encodeURIComponent(id));
      if(work!==job||!current(stamp,version)||p.turn_id!==job.id)return;
      const now=performance.now();
      if(phase!==p.phase){
        phase=p.phase;since=Math.max(now-100,lastPoll);
        const guide=phase==='identification'?'Vérification de votre voix…':phase==='inscription'?'Inscription de votre voix…':'Luma prépare sa réponse…';
        if(el('guide').textContent!==guide)el('guide').textContent=guide;
      }
      lastPoll=now;
      const delay=phase==='rappel_memoire'?680:phase==='reponse'?900:['inscription','identification'].includes(phase)?1500:Infinity;
      const text=typeof p.attente?.texte==='string'?p.attente.texte.trim():'';
      if(!text||now-since<delay||heardWaits.includes(text.toLocaleLowerCase('fr')))return;
      said=true;void say(text,stamp,version,p.attente.ton,true);
    }catch{}finally{polling=false;}
  };
  const timer=setInterval(poll,100),timeout=setTimeout(()=>job.ctl.abort(),90000);waiting.add(job.ctl);
  let heardLogged=null,heardRow=null,separatedLogged=false;
  try{
    let received=null,chain=Promise.resolve(),clip=null,ss=null,spoken=false,audioStarted=false;
    function sentence(row){
      said=true;clearInterval(timer);spoken=true;const caption=note('Luma',row.text);
      // Synthesize the next sentence while the previous sentence is playing.
      const begun=performance.now();
      const prepared=prepareVoice(row.text,row.ton,job.ctl.signal);
      chain=chain.then(async()=>{
        if(!current(stamp,version))return;
        await finishWaitingVoice();
        if(!current(stamp,version))return;
        if(!ss){
          stopSpeech();ss={ctl:job.ctl,sources:new Set(),source:null,waiting:false};
          ss.done=new Promise(resolve=>ss.finish=resolve);speaker=ss;
        }
        if(speaker!==ss)return;
        paint('speaking','Vous pouvez prendre la parole.');
        try{
          clip=await playVoice(prepared,ss,clip?.end||0,()=>speaker===ss&&current(stamp,version),delay=>{
            if(!audioStarted){
              audioStarted=true;sendMetric('speech_end_to_first_sound_ms',performance.now()-endedAt+delay);
              sendMetric('tts_first_chunk_ms',performance.now()-begun+delay);
            }
          })||clip;
          heardSegment(row.segment_id,id,clip,ss.ctl,caption);
        }catch(e){if(e.name!=='AbortError'&&current(stamp,version))note('Ligne','La lecture audio a été interrompue ; la réponse reste affichée.');}
      });
    }
    await Promise.allSettled([...captureJobs]);
    if(!current(stamp,version)||work!==job)return;
    const response=await request('dialogue/stream',body,job.ctl.signal);
    const reader=response.body.getReader(),decoder=new TextDecoder();let pendingText='';
    while(true){
      const {done,value}=await reader.read();if(done)break;
      pendingText+=decoder.decode(value,{stream:true});
      let cut;
      while((cut=pendingText.indexOf('\n\n'))>=0){
        const packet=pendingText.slice(0,cut);pendingText=pendingText.slice(cut+2);
        if(!packet.startsWith('data: '))continue;
        const row=JSON.parse(packet.slice(6));
        if(!current(stamp,version))continue;
        if(row.type==='sentence')sentence(row);
        if(row.type==='speaker'){
          updateConversationSpeaker(row);
          t.speakerFinal=true;clearSpeakerHint();
          const nextSpeaker=row.speaker_id||row.identity||'';
          if(currentSpeakerKey&&nextSpeaker!==currentSpeakerKey)hideUnplayedReplies();
          if(row.identity==='guest'&&identity==='owner')el('last-recall').textContent='Aucun';
          currentSpeakerName=row.name||'';currentSpeakerKey=row.speaker_id||row.identity||'';
          identity=['owner','guest'].includes(row.identity)?row.identity:'pending';paintIdentity();
          labelSpeaker(heardRow,currentSpeakerName,identity==='owner',row.recognition);
        }
        if(row.type==='transcript'&&row.final){el('partial').textContent='';heardRow=note('Vous',row.text);heardRow.dataset.turnId=job.id;heardLogged=row.text;}
        if(row.type==='separated_transcripts'){
          separatedLogged=separatedRows(row.items);t.speakerFinal=true;
          showOverlap(row.overlap);heardRow=null;
        }
        if(row.type==='result')received=row;
        if(row.type==='error'){const e=new Error(row.detail);e.code=row.code;throw e;}
      }
    }
    if(!received)throw new Error('Le dialogue a été interrompu.');
    const r=received;
    updateConversationSpeaker(r);
    if(!separatedLogged&&r.separated_transcripts?.length)separatedLogged=separatedRows(r.separated_transcripts);
    if(r.overlap)showOverlap(r.overlap);
    t.speakerFinal=true;clearSpeakerHint();
    await chain;
    if(clip&&current(stamp,version))await Promise.race([clip.finished,ss.done]);
    if(ss){ss.finish();if(speaker===ss)speaker=null;}
    r.stream_spoken=spoken;
    if(work!==job||!current(stamp,version))return;
    work=null;clearInterval(timer);await finishWaitingVoice();
    if(!current(stamp,version))return;
    if(identity==='owner'&&r.identity!=='owner'){
      el('last-recall').textContent='Aucun';
    }
    const nextSpeaker=r.speaker_id||r.identity||currentSpeakerKey;
    if(currentSpeakerKey&&nextSpeaker!==currentSpeakerKey)hideUnplayedReplies();
    currentSpeakerName=r.speaker_name||currentSpeakerName;currentSpeakerKey=nextSpeaker;
    identity=r.speaker_state==='uncertain'?'pending':['owner','guest'].includes(r.identity)?r.identity:'pending';paintIdentity();
    labelSpeaker(heardRow,r.speaker_name,identity==='owner',r.recognition);
    if(r.enrolled_now===true){el('identity').textContent='Enregistrée chez Basira';if(info)info.migration=false;privacyCopy(false);}
    if(identity==='owner'&&Number.isFinite(r.recall_ms))el('last-recall').textContent=Math.round(r.recall_ms)+' ms';
    if(!separatedLogged&&typeof r.heard==='string'&&r.heard&&heardLogged!==r.heard){
      const row=note('Vous',r.heard);row.dataset.turnId=job.id;labelSpeaker(row,r.speaker_name,identity==='owner',r.recognition);
    }
    if(typeof r.say==='string'&&!r.stream_spoken)await speakLine(r.say,stamp,version,r.ton,r.segment_id);
    el('partial').textContent='';
    if(current(stamp,version))listen(stamp);
  }catch(e){
    if(current(stamp,version)){
      if(speaker?.waiting)stopSpeech();
      if(!navigator.onLine){disconnect(true);return;}
      const detail='La réponse n’a pas abouti. '+errText(e);
      if(e.code==='generation_indisponible'){
        clearInterval(timer);work=null;
        note('Ligne',detail);
        // Keep listening; a provider failure must not trigger the same spoken prompt every turn.
        stopSpeech();
      }
      if(current(stamp,version))listen(stamp,detail);
    }
  }finally{clearTimeout(timeout);clearInterval(timer);waiting.delete(job.ctl);if(work===job)work=null;}
}
function loadPending(){try{const p=JSON.parse(localStorage.getItem(pendingKey));return p&&typeof p.id==='string'&&typeof p.callback==='boolean'?p:null;}catch{return null;}}
function savePending(p){try{if(p)localStorage.setItem(pendingKey,JSON.stringify(p));else localStorage.removeItem(pendingKey);}catch{}}
let pending=loadPending(), oldId=pending?.id||null;
function cancelMedia(){clearSpeakerHint();clearTimeout(captureReplyTimer);pendingCapturedReply=false;captureResponding=false;captureJobs.clear();voiceProgress.replaceChildren();voiceProgress.hidden=true;if(take?.ws)take.ws.close();clearPickup();clearTimeout(silenceTimer);silenceTimer=null;generation++;work=null;answerReady=false;answering=false;stopRing();stopSpeech();releaseMic();for(const ctl of waiting)ctl.abort();waiting.clear();clearTimeout(callbackTimer);callbackTimer=null;liveSince=0;}
function closeUtterances(){conversationSpeaker=null;conversationSpeakerRevision=-1;heardWaits.length=0;identity='pending';currentSpeakerName='';currentSpeakerKey='';clearJournal();paintCallThreads([],{});paintDossiers([],{});el('last-recall').textContent='Aucun';el('consent').checked=false;purgeConfirm=false;el('forget-info').hidden=true;el('forget-cancel').hidden=true;el('forget').textContent=forgetLabel();}
async function begin(wasCallback=false){
  if(busy||finishing||(!wasCallback&&state!=='idle')||(wasCallback&&state!=='callback'))return;
  const stamp=++seq;busy=true;call=null;cancelMedia();closeUtterances();paint('preparing',wasCallback?'Luma rappelle sur votre ligne locale…':'Ouverture de la ligne locale…');
  try{
    const language=el('call-language').value;
    const r=await api('start',language==='fr'||language==='en'?{language}:{},true);
    if(typeof r.call_id!=='string'||!r.call_id)throw new Error('Identifiant d’appel manquant.');
    if(stamp!==seq){await api('hangup',{call_id:r.call_id,callback:false},true).catch(()=>{pending={id:r.call_id,callback:false};savePending(pending);});return;}
    call=r.call_id;oldId=call;resume=wasCallback||r.reprise===true;permissionNeeded=(r.needs_consent??info?.needs_consent??true)!==false;contactName=typeof r.contact_name==='string'?r.contact_name.trim().slice(0,60):'';
    callLanguage=r.language==='en'?'en':'fr';
    // Un rechargement imprévu offre une reprise seulement sur un nouveau geste.
    privacyCopy(r.migration===true);pending=null;savePending({id:call,callback:true});
    // Alimenter la référence de la sonnerie avant le décroché, sans ouvrir le micro.
    await prepareAudio(stamp);if(!active(stamp))return;
    paint('ringing',resume?'Luma vous rappelle. Vos échanges précédents sont accessibles après reconnaissance de votre voix.':'Un appel de Luma arrive sur cette page.');
    startRing();
  }catch(e){if(stamp===seq){if(wasCallback){paint('callback','Impossible de rétablir la ligne. Vous pouvez réessayer ou annuler le rappel.');
      el('action-label').textContent='Réessayer le rappel';el('main-action').disabled=false;}
      else paint('unavailable',errText(e));}}
  finally{busy=false;}
}
async function answer(){
  if(state!=='ringing'||answering||permissionNeeded&&!el('consent').checked)return;
  const stamp=seq,id=call,agree=permissionNeeded&&el('consent').checked;
  answering=true;stopRing();paint('opening','Décrochage…');
  // Ces trois opérations commencent dans le geste réel. Le droit d'écouter
  // l'appel est indépendant de l'autorisation accordée au microphone.
  refreshSound(stamp);activateMic(stamp);
  try{
    const r=await api('answer',{call_id:id,consent:agree});if(!active(stamp))return;
    if(r.ok!==true)throw new Error('Le correspondant ne peut pas décrocher.');
    answerReady=true;liveSince=Date.now();queuedGreeting={stamp,r};listen(stamp);paintMedia();deliverGreeting();
  }catch(e){
    if(active(stamp)){clearPickup();dropInput();if(!navigator.onLine)disconnect(true);else{paint('ringing',errText(e));startRing();}}
  }finally{if(active(stamp))answering=false;}
}
async function deliverGreeting(){
  if(!queuedGreeting||audioCtx?.state!=='running')return;
  const {stamp,r}=queuedGreeting;queuedGreeting=null;
  if(!active(stamp)||!answerReady||take?.confirmed)return;
  const version=generation;
  if(typeof r.say==='string'&&r.say.trim())await speakLine(r.say,stamp,version,r.ton,r.segment_id);
  else if(resume&&!work){
    const hello=async()=>{
      if(!current(stamp,version)||take?.confirmed||work||!['listening','muted'].includes(state))return;
      if(take?.started||take?.onset){silenceTimer=setTimeout(hello,140);return;}
      await speakLine(callLanguage==='en'?'Hello?':'Allô ?',stamp,version);
      if(current(stamp,version))listen(stamp);
    };
    silenceTimer=setTimeout(hello,micStage==='ready'?720:380);
  }
  if(current(stamp,version))listen(stamp);
}
async function settlePending(stamp){
  const action=pending;if(!action)return true;
  try{await api('hangup',{call_id:action.id,callback:action.callback},true);}
  catch(e){if(e.http!==409)return false;}
  if(stamp!==seq||pending!==action)return false;
  pending=null;savePending(null);return true;
}
function scheduleCallback(stamp,deadline){
  clearTimeout(callbackTimer);
  const tick=async()=>{
    if(stamp!==seq||state!=='callback')return;
    const remaining=Math.max(0,Math.ceil((deadline-Date.now())/1000));
    if(remaining){el('guide').textContent='Luma vous rappellera dans '+remaining+' seconde'+(remaining>1?'s':'')+'.';callbackTimer=setTimeout(tick,220);return;}
    if(!navigator.onLine){el('guide').textContent='Le rappel reprendra dès le retour de la connexion.';return;}
    if(pending&&!(await settlePending(stamp))){if(stamp===seq){el('guide').textContent='En attente du retour du serveur local…';callbackTimer=setTimeout(tick,1500);}return;}
    if(stamp===seq)await begin(true);
  };tick();
}
async function disconnect(wantsCallback){
  if(state==='idle'&&!call&&!pending)return;
  const previous=call||pending?.id||oldId,stamp=++seq;call=null;cancelMedia();
  if(previous){pending={id:previous,callback:wantsCallback};savePending(pending);}
  if(wantsCallback){
    closeUtterances();paint('callback','Luma vous rappellera dans 4 secondes.');
    const deadline=Date.now()+4000;
    await settlePending(stamp);
    if(stamp===seq)scheduleCallback(stamp,deadline);
  }else{
    paint('stopping','Fermeture de la ligne…');
    const done=await settlePending(stamp);
    if(stamp!==seq)return;oldId=null;
    if(!done){finishing=true;paint('idle','Appel interrompu. La fermeture sera confirmée au retour du serveur.');}
    else{finishing=null;await refresh();if(stamp===seq&&state==='stopping')paint(info?.can_start?'idle':'unavailable','L’appel est terminé.');}
  }
}
async function retryFinal(){
  if(pending&&!pending.callback&&!call&&navigator.onLine){const stamp=seq;
    if(await settlePending(stamp)){finishing=null;oldId=null;await refresh();}}
}
async function forget(){
  if(!['idle','unavailable'].includes(state)||finishing||!mayForget())return;
  if(!purgeConfirm){purgeConfirm=true;el('forget-info').hidden=false;el('forget-cancel').hidden=false;el('forget').textContent='Confirmer le retrait';return;}
  el('forget').disabled=true;
  try{
    const r=await api('forget',{},true);closeUtterances();await refresh();
    el('guide').textContent=r.ok===false||r.call_memory?.failed?
      'Empreinte retirée et copie locale effacée. La suppression des échanges partagés dans Basira n’est pas confirmée.':
      'Empreinte retirée. La copie locale est effacée.';
  }
  catch(e){el('guide').textContent=errText(e);el('forget').disabled=false;}
}
el('main-action').addEventListener('click',()=>{
  try{
    if(state==='idle'){unlock();begin();}
    else if(state==='ringing')answer();
    else if(state==='unavailable')refresh();
    else if(state==='callback'){unlock();scheduleCallback(seq,Date.now());}

  }catch(e){el('guide').textContent=errText(e);}
});
el('mic-action').addEventListener('click',()=>{if(call&&answerReady)activateMic(seq);});
el('audio-action').addEventListener('click',()=>{if(call&&answerReady)refreshSound(seq);});
el('clip').addEventListener('click',finishClip);
el('cut').addEventListener('click',()=>disconnect(true));
el('end').addEventListener('click',()=>disconnect(false));
el('consent').addEventListener('change',()=>{if(state==='ringing')paint('ringing',lastGuide);});
el('forget').addEventListener('click',forget);
el('forget-cancel').addEventListener('click',()=>{purgeConfirm=false;el('forget-info').hidden=true;el('forget-cancel').hidden=true;el('forget').textContent=forgetLabel();});
window.addEventListener('offline',()=>{if(call)disconnect(true);});
window.addEventListener('online',()=>{if(state==='callback')scheduleCallback(seq,Date.now()+4000);else{retryFinal();refresh();}});
window.addEventListener('pagehide',()=>{
  const id=call||pending?.id;if(!id)return;const next={id,callback:call?true:pending.callback};
  savePending(next);cancelMedia();
  fetch('/api/hangup',{method:'POST',headers:{'Content-Type':'application/json','X-Appel-Local':'1'},body:JSON.stringify({call_id:id,callback:next.callback}),keepalive:true}).catch(()=>{});
});
document.addEventListener('visibilitychange',()=>{if(!document.hidden){if(!call&&state!=='callback')refresh();retryFinal();}});
paint('idle','Vérification des services locaux…');
if(pending?.callback){paint('callback','La page a été rechargée. Relancez le rappel quand vous êtes prêt.');el('action-label').textContent='Relancer le rappel';el('main-action').disabled=false;}
if(pending&&!pending.callback){finishing=true;retryFinal();}
refresh();
setInterval(()=>{retryFinal();if(!call&&(state==='idle'||state==='unavailable'))refresh();},15000);
