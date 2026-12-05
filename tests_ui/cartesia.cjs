/* Real browser + actual app.js, delayed synthetic PCM server. No microphone or paid API. */
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const http=require('node:http');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const root=path.resolve(__dirname,'..');
const pause=ms=>new Promise(r=>setTimeout(r,ms));
function frame(){
  const pcm=Buffer.alloc(14400),head=Buffer.alloc(4);head.writeUInt32BE(pcm.length);
  for(let i=0;i<pcm.length/2;i++)pcm.writeInt16LE(Math.round(6000*Math.sin(i/24000*2*Math.PI*180)),i*2);
  return Buffer.concat([head,pcm]);
}
async function main(){
  let upstreamClosed=false,finishedAt=0;const deliveries=[];
  const server=http.createServer(async(req,res)=>{
    if(req.url==='/api/status')return res.end(JSON.stringify({can_start:true,enrolled:true,modele:{ok:true},memoire:{ok:true},voix:{provider:'cartesia',streaming:true}}));
    if(req.url==='/api/supervision')return res.end('{}');
    if(req.url==='/api/delivered'){
      let raw='';for await(const part of req)raw+=part;
      const body=JSON.parse(raw);deliveries.push({id:body.segment_id,at:Date.now()});
      res.setHeader('Content-Type','application/json');return res.end(JSON.stringify({ok:true}));
    }
    if(req.url==='/api/say/stream'){
      let raw='';for await(const part of req)raw+=part;
      const body=JSON.parse(raw);assert.equal(req.headers['x-appel-local'],'1');
      assert.deepEqual(Object.keys(body).sort(),['call_id','text','ton','turn_id']);
      res.writeHead(200,{'Content-Type':'application/octet-stream','X-Audio-Protocol':'pcm16le-framed','X-Audio-Sample-Rate':'24000'});
      const bytes=frame();res.write(bytes.subarray(0,2));await pause(5);res.write(bytes.subarray(2,101));await pause(5);res.write(bytes.subarray(101));
      if(body.text==='hold'){
        res.on('close',()=>{upstreamClosed=true;});
        return;
      }
      await pause(100);
      if(body.text==='failure'){res.end(Buffer.from([255,255,255,255]));return;}
      res.write(bytes);await pause(20);finishedAt=Date.now();res.end(Buffer.alloc(4));return;
    }
    const file=req.url==='/'?'index.html':req.url.slice(1);
    if(!['index.html','app.js','style.css','assets/favicon-sawm-company.svg'].includes(file)){res.writeHead(404);res.end();return;}
    const type=file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':file.endsWith('.svg')?'image/svg+xml':'text/html';
    res.setHeader('Content-Type',type);res.end(fs.readFileSync(path.join(root,file)));
  });
  await new Promise(r=>server.listen(0,'127.0.0.1',r));
  const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true,
    args:['--mute-audio','--autoplay-policy=no-user-gesture-required','--disable-background-networking']});
  try{
    const page=await browser.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));
    await page.goto('http://127.0.0.1:'+server.address().port);
    await page.waitForFunction(()=>window.eval('info')?.voix?.streaming);
    await page.evaluate(async()=>{
      window.starts=[];window.stops=[];
      const start=AudioBufferSourceNode.prototype.start,stop=AudioBufferSourceNode.prototype.stop;
      AudioBufferSourceNode.prototype.start=function(at){window.starts.push({at,length:this.buffer.duration,wall:Date.now()});return start.call(this,at);};
      AudioBufferSourceNode.prototype.stop=function(...args){window.stops.push(Date.now());return stop.apply(this,args);};
      await unlock();call='synthetic';seq=1;generation=1;
    });
    await page.evaluate(()=>say('progressive',1,1,'chaleureux',false,'played-segment',note('Luma','PUBLIC_HEARD_TEXT')));
    await pause(100);assert.deepEqual(deliveries.map(x=>x.id),['played-segment']);
    const starts=await page.evaluate(()=>window.starts);
    assert.equal(starts.length,2);
    assert.ok(starts[0].wall<finishedAt-60,'first playable buffer must precede completion');
    const gap=(starts[1].at-starts[0].at-starts[0].length)*1000;
    assert.ok(Math.abs(gap)<1,'stream chunk scheduling gap '+gap);
    await page.evaluate(()=>{window.starts=[];window.testSpeech=say('hold',1,1,'chaleureux',false,'cancelled-segment',note('Luma','PRIVATE_UNPLAYED_SENTINEL'));});
    await page.waitForFunction(()=>window.starts.length===1);
    const before=Date.now();await page.evaluate(()=>stopSpeech());
    await page.evaluate(()=>window.testSpeech);await pause(100);
    await page.evaluate(()=>hideUnplayedReplies());
    assert.ok(!(await page.locator('#transcript').innerText()).includes('PRIVATE_UNPLAYED_SENTINEL'));
    assert.ok((await page.locator('#transcript').innerText()).includes('PUBLIC_HEARD_TEXT'));
    assert.ok(upstreamClosed,'fetch cancellation must close the upstream connection');
    assert.equal(await page.evaluate(()=>window.starts.length),1);
    assert.ok(await page.evaluate(()=>window.stops.length>0));
    const cancelMs=Date.now()-before;
    await page.evaluate(()=>say('failure',1,1,'chaleureux',false,'failed-segment'));
    assert.deepEqual(deliveries.map(x=>x.id),['played-segment']);
    assert.equal(await page.evaluate(()=>window.eval('speaker')),null);
    assert.deepEqual(errors,[]);
    const result={simulated_provider:true,external_calls:0,physical_microphone:false,physical_output:'muted',
      first_buffer_before_completion:true,split_headers_and_samples:true,scheduled_gap_ms:Math.round(gap),
      cancellation_closed_upstream:true,cancel_observation_ms:cancelMs,mid_stream_error_stopped_audio:true,
      natural_playback_acknowledged:true,cancelled_and_failed_speech_not_acknowledged:true,
      unplayed_caption_redacted_on_handoff:true,played_caption_retained_on_handoff:true,javascript_errors:errors.length};
    if(process.env.LUMA_UI_PROOF)fs.writeFileSync(process.env.LUMA_UI_PROOF,JSON.stringify(result,null,2));
    console.log(JSON.stringify(result,null,2));
  }finally{await browser.close();server.closeAllConnections();await new Promise(r=>server.close(r));}
}
main().catch(e=>{console.error(e);process.exitCode=1;});
