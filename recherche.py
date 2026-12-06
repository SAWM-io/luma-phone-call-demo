"""Read-only specialist agents. Public search never receives private memory or voice IDs."""
import asyncio
import json
import os
from pathlib import Path
import re
import httpx
from temps_reel import emit

CATALOGUE = {'name':'Lampe Luma (produit fictif de démonstration)', 'price':'49 € TTC',
             'brightness_levels':3,'autonomy':'8 heures', 'order_available':False}

class Recherche:
    def __init__(self):
        self.http=httpx.AsyncClient(timeout=httpx.Timeout(3.2,connect=1.5),follow_redirects=False,
                                    headers={'User-Agent':'SAWM-Luma-Demo/7 (read-only research)'})

    @staticmethod
    def plan(text):
        t=text.casefold()
        web=bool(re.search(r'\b(cherche|recherche|internet|sur le web|actualité|actualités|météo|qui est|qu.est.ce que|explique|kenya|solaire|énergie|comment fonctionne)\b',t))
        business=bool(re.search(r'lampe|prix|coût|garantie|livrais|autonomie|commander',t))
        return web,business

    async def web(self,text):
        # Remove likely phone numbers/emails; no caller context is added to this public query.
        query=re.sub(r'\b[\w.+-]+@[\w.-]+\b|(?:\+?\d[\d .()-]{7,}\d)','',text)[:220]
        emit('agent.start',agent='web',query=query)
        try:
            key=os.getenv('BRAVE_SEARCH_API_KEY','')
            if key:
                r=await self.http.get('https://api.search.brave.com/res/v1/web/search',
                    params={'q':query,'count':4,'search_lang':'fr'},headers={'X-Subscription-Token':key})
                r.raise_for_status()
                rows=[dict(title=x.get('title',''),url=x.get('url',''),text=x.get('description',''))
                      for x in r.json().get('web',{}).get('results',[])[:4]]
                provider='Brave'
            else:
                # Real, free public encyclopedia search; explicitly limited, never called a general web engine.
                r=await self.http.get('https://fr.wikipedia.org/w/api.php',params={
                    'action':'query','format':'json','list':'search','srsearch':query,'srlimit':3})
                r.raise_for_status()
                rows=[dict(title=x['title'],url='https://fr.wikipedia.org/?curid='+str(x['pageid']),
                           text=re.sub('<[^>]+>','',x.get('snippet','')))
                      for x in r.json().get('query',{}).get('search',[])]
                provider='Wikipédia (recherche encyclopédique)'
            rows=[{**x,'text':x['text'][:900], 'kind':'public_web','provider':provider} for x in rows if x['url'].startswith('https://')]
            emit('agent.done',agent='web',sources=rows,provider=provider)
            return rows
        except (httpx.HTTPError,ValueError,KeyError):
            emit('agent.error',agent='web',error='Recherche publique indisponible')
            return [{'kind':'tool_error','text':'Recherche publique indisponible. Ne prétends pas avoir vérifié une information actuelle.'}]

    async def documents(self,text):
        folder=os.getenv('LUMA_DOCUMENTS_DIR')
        if not folder: return []
        terms=set(re.findall(r'[^\W_]{4,}',text.casefold()))
        def read():
            root=Path(folder).expanduser().resolve(); rows=[]
            for p in list(root.glob('*.txt'))[:40]+list(root.glob('*.md'))[:40]:
                if p.is_symlink() or p.stat().st_size>200000: continue
                content=p.read_text(errors='replace')
                score=sum(word in content.casefold() for word in terms)
                if score: rows.append((score,{'kind':'document','title':p.name,'text':content[:1800]}))
            return [r for _,r in sorted(rows,key=lambda x:-x[0])[:3]]
        emit('agent.start',agent='documents')
        rows=await asyncio.to_thread(read)
        emit('agent.done',agent='documents',sources=rows)
        return rows

    async def run(self,text):
        web,business=self.plan(text)
        tasks=[]
        if web: tasks.append(self.web(text))
        if os.getenv('LUMA_DOCUMENTS_DIR'): tasks.append(self.documents(text))
        rows=[]
        if business:
            emit('agent.done',agent='business',action='catalogue.read_only')
            rows.append({'kind':'business_catalogue','text':json.dumps(CATALOGUE,ensure_ascii=False)})
        if tasks:
            results=await asyncio.gather(*tasks,return_exceptions=True)
            for r in results:
                if isinstance(r,list): rows.extend(r)
        return rows

    async def close(self): await self.http.aclose()
