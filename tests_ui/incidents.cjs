'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {createHash} = require('node:crypto');
const path = require('node:path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const app = process.env.LUMA_UI_DIR || path.resolve(__dirname, '..');
const origin = 'http://localhost:49388';
const debut = 'Je vous propose de commencer par le premier réglage.';
const suite = 'Vous pouvez ensuite ouvrir votre livre et regarder si la lumière vous convient.';
const replique = debut + ' ' + suite;
const reprise = 'Oui, je vous entends à nouveau.';
const secours = 'Je n’ai pas pu répondre. Vous pouvez reprendre ?';
const detail = 'DeepSeek est momentanément indisponible.';
const durees = new Map([[debut, 397], [suite, 293], [secours, 459], [reprise, 357]]);

function wav(ms) {
  const rate = 24000, n = Math.round(ms * rate / 1000), b = Buffer.alloc(44 + 2 * n);
  b.write('RIFF'); b.writeUInt32LE(36 + 2*n, 4); b.write('WAVEfmt ', 8);
  b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22);
  b.writeUInt32LE(rate, 24); b.writeUInt32LE(2*rate, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34);
  b.write('data', 36); b.writeUInt32LE(n*2, 40);
  for (let i=0;i<n;i++) b.writeInt16LE(Math.round(2200*Math.sin(i*.083)),44+i*2);
  return b;
}

async function waitFor(check, message) {
  const limite = Date.now() + 10000;
  while (!check()) {
    if (Date.now() > limite) throw Error(message);
    await new Promise(resolve => setTimeout(resolve, 20));
  }
}

async function test() {
  const browser = await chromium.launch({headless:true, executablePath:process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    args:['--mute-audio','--disable-background-networking','--disable-component-update','--no-first-run']});
  try {
    const page = await browser.newPage(), ids = [], lectures = [], erreurs = [], statutsDialogue = [];
    let empreinteJS = '';
    const types = {'.html':'text/html','.js':'application/javascript','.css':'text/css','.woff2':'font/woff2','.webp':'image/webp','.svg':'image/svg+xml'};
    page.on('pageerror', e => erreurs.push(e.message));
    await page.addInitScript(() => {
      window.lues = [];
      const ancien = AudioBufferSourceNode.prototype.start;
      AudioBufferSourceNode.prototype.start = function(...args) {
        if (!this.microSimule && this.buffer) {
          const ms = Math.round(this.buffer.duration * 1000);
          this.addEventListener('ended', () => window.lues.push(ms));
        }
        return ancien.apply(this, args);
      };
      Object.defineProperty(navigator.mediaDevices, 'getUserMedia', {value: async () => {
        const ctx = new AudioContext(), sortie = ctx.createMediaStreamDestination();
        await ctx.resume();
        window.parle = () => {
          const sr = ctx.sampleRate, b = ctx.createBuffer(1, Math.round(sr*.70), sr), s = b.getChannelData(0);
          let phase = 0;
          for(let i = 0; i < s.length; i++) {
            const t = i / sr;
            phase += 2*Math.PI*(155+35*Math.sin(9*t)+13*Math.sin(32*t))/sr;
            s[i] = .17*(.7+.27*Math.cos(21*t))*(Math.sin(phase)+.49*Math.sin(3*phase)+.25*Math.sin(6*phase));
          }
          const node = ctx.createBufferSource(); node.microSimule = true;
          node.buffer = b; node.connect(sortie); node.start();
        };
        return sortie.stream;
      }});
    });
    await page.route('**/*', async route => {
      const req=route.request(), url=new URL(req.url());
      if (url.protocol==='blob:') return route.continue();
      assert.equal(url.origin,origin);
      const p = url.pathname;
      if (!p.startsWith('/api/')) {
        const file=path.resolve(app,p==='/'?'index.html':p.slice(1));
        if(!file.startsWith(app+'/') || !fs.existsSync(file)) return route.fulfill({status:404});
        const body=fs.readFileSync(file);
        if (p==='/app.js') empreinteJS=createHash('sha256').update(body).digest('hex');
        return route.fulfill({body,contentType:types[path.extname(file)]});
      }
      const data=req.method()==='POST'?req.postDataJSON():null;
      if (data) assert.equal(req.headers()['x-appel-local'],'1');
      switch(p) {
        case '/api/status': return route.fulfill({json:{can_start:true,enrolled:true,needs_consent:false,modele:{ok:true},memoire:{ok:true}}});
        case '/api/start': return route.fulfill({json:{call_id:'banc-incidents',enrolled:true,needs_consent:false}});
        case '/api/answer': return route.fulfill({json:{ok:true,say:''}});
        case '/api/progress': return route.fulfill({json:{phase:'repos'}});
        case '/api/hangup': return route.fulfill({json:{}});
        case '/api/dialogue': {
          assert.equal(data.call_id,'banc-incidents');
          assert.ok(Buffer.from(data.audio,'base64').length>8000);
          assert.ok(!ids.includes(data.turn_id)); ids.push(data.turn_id);
          statutsDialogue.push(ids.length===3?503:200);
          if (ids.length===3) return route.fulfill({status:503,json:{code:'generation_indisponible',detail}});
          assert.ok(ids.length<=4);
          return route.fulfill({json:{heard:'Question de banc '+ids.length,say:ids.length<=2?replique:reprise,ton:'pose',identity:'owner'}});
        }
        case '/api/say': {
          const turn=ids.length, text=data.text;
          assert.ok(durees.has(text),text); assert.equal(data.ton,'pose');
          const prior=lectures.filter(e=>e.turn===turn&&e.text===text).length;
          const status=text===suite && (turn===2 || turn===1 && prior===0)?503:200;
          lectures.push({turn,text,status});
          if(status===503) return route.fulfill({status,json:{detail:'Moteur vocal de banc indisponible.'}});
          return route.fulfill({body:wav(durees.get(text)),contentType:'audio/wav'});
        }
        default: throw Error('Route surprenante '+p);
      }
    });
    await page.goto(origin);
    const action=page.locator('#main-action');
    await action.click(); await page.waitForSelector('body[data-state="ringing"]');
    await action.click(); await page.waitForSelector('body[data-state="listening"]');
    const result={chrome:await browser.version(),micro_physique:false,sortie_physique:'muette',services:'simulés',cas:[]};
    for (const [tour,attendues,sons] of [[1,[200,503,200],[397,293]],[2,[200,503,503],[397]],[3,[200],[459]],[4,[200],[357]]]) {
      const offset=await page.evaluate(()=>window.lues.length);
      await page.evaluate(()=>window.parle());
      await waitFor(()=>ids.length===tour && lectures.filter(x=>x.turn===tour).length>=attendues.length,'Tour non traité '+tour);
      await page.waitForFunction(n=>window.lues.length>=n,offset+sons.length,{timeout:6000});
      await page.waitForSelector('body[data-state="listening"]');
      const reqs=lectures.filter(x=>x.turn===tour),joues=await page.evaluate(n=>window.lues.slice(n),offset);
      assert.deepEqual(joues,sons); assert.deepEqual(reqs.map(x=>x.status),attendues);
      const journal=page.locator('#transcript li');
      if (tour<=2) {
        assert.deepEqual(reqs.map(x=>x.text),[debut,suite,suite]);
        assert.equal(await journal.filter({hasText:replique}).count(),tour);
        assert.equal(await journal.filter({hasText:'La fin de la réponse n’a pas pu être lue.'}).count(),tour===2?1:0);
      }
      if (tour===3) {
        assert.equal(reqs[0].text,secours);
        assert.ok(await journal.filter({hasText:detail}).isVisible());
        assert.ok(await journal.filter({hasText:secours}).isVisible());
        assert.ok((await page.locator('#guide').innerText()).includes(detail));
      }
      if (tour===4) assert.ok(await journal.filter({hasText:reprise}).isVisible());
      result.cas.push({tour,statuts_voix:reqs.map(x=>x.status),wav_lus_jusqu_au_bout_ms:joues,
        reprise_du_debut:tour<=2?reqs.filter(x=>x.text===debut).length-1:0});
    }
    assert.deepEqual(erreurs,[]);assert.equal(new Set(ids).size,4);
    await page.locator('#end').click();
    assert.equal(empreinteJS.length,64); assert.deepEqual(statutsDialogue,[200,200,503,200]);
    result.app_js_sha256=empreinteJS; result.statuts_dialogue=statutsDialogue;
    result.panne_voix_affichee=true;result.panne_flash_affichee_et_annoncee=true;result.tour_suivant_termine=true;
    const fichier=process.env.LUMA_INCIDENTS_PREUVE || '/private/tmp/sawm-luma-incidents-v5.json';
    fs.writeFileSync(fichier,JSON.stringify(result,null,2)+'\n');console.log(JSON.stringify(result));
  } finally {await browser.close();}
}
test().catch(e=>{console.error(e);process.exitCode=1;});
