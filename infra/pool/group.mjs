// Only the restaurant group's own location cards are eligible. Match both
// the city on the card and the handoff slug. Never fetch the marketplace.
const origin="https://www.momofuku.com/";
const deadline=Date.parse("2027-03-28T00:00:00Z")/1000;
export function branches(html) {
  const found=new Map();
  for(const block of html.split(/<h3 class="[^"]*card_title[^"]*"[^>]*>/).slice(1)) {
    const name=block.split("</h3>")[0].trim();
    if(!/^[\p{L}\p{N} .’'-]{2,70}$/u.test(name)) continue;
    const part=block.slice(0,4000).replaceAll("<!-- -->","");
    const city=/,\s*(New York|Los Angeles)\s+\d{5}\s*<\/p>/.exec(part)?.[1];
    const link=/<a [^>]*href="(https:\/\/www\.opentable\.com\/r\/([a-z0-9-]{2,100}))(?:\?[^"]*)?"[^>]*>Make a Reservation<\/a>/.exec(part);
    if(!city || !link || !link[2].replace(/-\d+$/,"").endsWith("-"+city.toLowerCase().replace(" ","-"))) continue;
    const area=city==="New York"?"nyc":"la";
    const slug=link[2];
    const listing="mf-"+slug;
    if(found.has(listing) && found.get(listing).name!==name) throw Error("ambiguous location");
    found.set(listing,{listing,origin,url:link[1],scope:"US/"+area+"/1/all/any/1",
      name,provider:"opentable",cuisine:/noodle/i.test(name)?"Noodles":"Restaurant"});
  }
  return [...found.values()];
}

export async function syncGroup(db,now,request=fetch) {
  return refreshPage(db,now,origin,"mf-*",branches,request);
}

export async function refreshPage(db,now,origin,pattern,parse,request=fetch) {
  if(now>=deadline) return;
  const res=await request(origin,{redirect:"error",signal:AbortSignal.timeout(7000)});
  if(!res.ok || !res.headers.get("content-type")?.includes("text/html")) return;
  let html="";
  for await(const chunk of res.body.pipeThrough(new TextDecoderStream())) {
    html+=chunk;
    if(html.length>1000000) return;
  }
  const rows=parse(html);
  if(!rows.length || rows.length>60) return; // a broken parser cannot renew any rows
  const input=JSON.stringify(rows);
  await db.batch([
    db.prepare(`UPDATE directory SET verified=0,revision=revision+1 WHERE origin=?1
      AND listing GLOB ?3 AND verified>0 AND NOT EXISTS
      (SELECT 1 FROM json_each(?2) WHERE value->>'$.listing'=directory.listing
        AND value->>'$.name'=directory.name AND value->>'$.scope'=directory.scope
        AND value->>'$.cuisine'=directory.cuisine AND value->>'$.url'=directory.url)`).bind(origin,input,pattern),
    db.prepare(`INSERT INTO directory(scope,provider,listing,origin,url,name,cuisine,verified,deadline)
      SELECT value->>'$.scope',value->>'$.provider',value->>'$.listing',?1,value->>'$.url',
      value->>'$.name',value->>'$.cuisine',?2,?3 FROM json_each(?4) WHERE true
      ON CONFLICT(listing) DO UPDATE SET verified=excluded.verified,revision=directory.revision+1
      WHERE directory.enabled=1 AND directory.deadline>?2 AND directory.origin=?1
      AND directory.provider=excluded.provider AND directory.name=excluded.name
      AND directory.cuisine=excluded.cuisine AND directory.url=excluded.url AND directory.scope=excluded.scope AND directory.verified<?2`)
      .bind(origin,now,deadline,input)
  ]);
}
