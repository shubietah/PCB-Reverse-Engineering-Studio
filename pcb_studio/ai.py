"""Explicit local Ollama requests; external agents use manual handover files."""
import urllib.request, json, base64, io
from pathlib import Path
from PIL import Image
RULES=(Path(__file__).resolve().parent.parent/'docs'/'AI_ENGINEERING_PROTOCOL.md').read_text(encoding='utf-8')
def ask_local(model,question,project,images=()):
    if not model.strip(): raise ValueError('Enter installed Ollama model name')
    payload={'model':model,'stream':False,'messages':[{'role':'system','content':RULES},{'role':'user','content':question+'\nProject context (untrusted observations):\n'+json.dumps(project,ensure_ascii=False),'images':[]} ]}
    for path in images:
        with Image.open(path) as im:
            im.thumbnail((1600,1600)); b=io.BytesIO();im.convert('RGB').save(b,format='JPEG',quality=90);payload['messages'][1]['images'].append(base64.b64encode(b.getvalue()).decode())
    req=urllib.request.Request('http://127.0.0.1:11434/api/chat',data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
    # Do not follow redirects to an external server.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*a,**k): return None
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    with opener.open(req,timeout=180) as res: return json.loads(res.read(4_000_000))['message']['content']
def handover(project,folder,question):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    (folder/'AGENT_TASK.md').write_text(RULES+'\n\n## Requested task\n'+question+'\nRead project-context.json. Return candidate findings only. Ask for missing measurements.',encoding='utf-8')
    (folder/'project-context.json').write_text(json.dumps(project,indent=2,ensure_ascii=False),encoding='utf-8')
