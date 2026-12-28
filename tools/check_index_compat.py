"""Run two local client versions against actual v1 response bytes, without external reads."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tabetai.providers import venue_index


def main():
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "legacy.py"
        file.write_bytes(subprocess.check_output(
            ["git","show","e7acfb4:src/tabetai/providers/venue_index.py"], cwd=ROOT))
        spec = importlib.util.spec_from_file_location("legacy",file)
        previous = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(previous)
        key = venue_index.digest("Demo","Ginza")
        assert previous.digest("Demo","Ginza") == key
        source = """
import worker from './infra/index/worker.mjs';
const venue = {provider:"tabelog",area:"Ginza",name:"Demo",
               url:"https://tabelog.com/tokyo/A0000/A000000/00000001/"};
for (const results of [[venue],[]]) {
  const env = {LIMIT:{limit:async()=>({success:true})},
               DB:{prepare:()=>({bind:()=>({all:async()=>({results})})})}};
  const req = new Request("https://example.invalid/v1/JP/"+process.argv[1],
                          {headers:{"If-None-Match":'"old"'}});
  const r = await worker.fetch(req,env);
  console.log(JSON.stringify([r.status,r.headers.get("Cache-Control"),await r.text()]));
}
"""
        replies = subprocess.check_output(["node","--input-type=module","-e",source,key],cwd=ROOT,text=True)
        for client in (previous,venue_index):
            for index, line in enumerate(replies.splitlines()):
                status, cache, body = json.loads(line)
                reply = MagicMock(status=status,headers={"Cache-Control":cache})
                reply.geturl.return_value = client.BASE+key
                reply.read.return_value = body.encode()
                with patch.object(client,"urlopen") as request:
                    request.return_value.__enter__.return_value = reply
                    hit = client.lookup("Demo","Ginza")
                assert status == (200,204)[index] and bool(hit) == (index == 0)
                print(client.__name__, status, "hit" if hit else "miss")


if __name__ == "__main__":
    main()
