// Trend collection and Muse use the same calendar day across all four feeds.
export const trendDay = now => new Date(now+9*3600000).toISOString().slice(0,10);
const markets = ["JP","TW","KR","US"];
const invalid = () => Response.json({error:"invalid trend feed"},{status:400});
const MAX_BYTES=65536, MAX_ROWS=256;
const object=value=>value!==null&&typeof value==="object"&&!Array.isArray(value);
const number=(value,min,max)=>Number.isFinite(value)&&value>=min&&value<=max;
const day=value=>typeof value==="string"&&/^\d{4}-\d{2}-\d{2}$/.test(value)&&
  Number.isFinite(Date.parse(value))&&new Date(Date.parse(value)).toISOString().slice(0,10)===value;
const fields=(value,required,optional,strict)=>object(value)&&required.every(k=>Object.hasOwn(value,k))&&
  (!strict||Object.keys(value).every(k=>required.includes(k)||optional.includes(k)));
const project=(value,keys)=>Object.fromEntries(keys.filter(k=>Object.hasOwn(value,k)).map(k=>[k,value[k]]));
const common=["schema_version","market","learned","expires","trends"];
const jpKeys=["dish","genre","month","url","searches","readers","months"];
const marketKeys=["dish","searches","parts","of_peak"];

function japanese(row,waiting,strict) {
  if(!fields(row,jpKeys,["of_peak"],strict)||typeof row.dish!=="string"||
    !/^[\u3005-\u30ff\u4e00-\u9fff]{2,15}$/.test(row.dish)||typeof row.genre!=="string"||
    !/^[a-z][a-z0-9_]{0,39}$/.test(row.genre)||typeof row.month!=="string"||
    !/^20\d\d-(0[1-9]|1[0-2])$/.test(row.month)||
    row.url!=="https://www.hotpepper.jp/ggs/research/article/keyword/"+row.month.replace("-","")||
    !(Number.isFinite(row.searches)&&row.searches>=1.5&&row.searches<1000)||
    !(row.readers===null||(Number.isFinite(row.readers)&&row.readers>=0&&row.readers<1000))||
    !Number.isSafeInteger(row.months)||row.months<1||row.months>4||
    (Object.hasOwn(row,"of_peak")&&row.of_peak!==null&&!number(row.of_peak,0,10))) return null;
  const confirmed=((row.readers??0)>=1.2||row.months>=2)&&(row.of_peak==null||row.of_peak>=0.6);
  if(confirmed===waiting) return null;
  return project(row,[...jpKeys,"of_peak"]);
}
function regional(row,market,strict) {
  if(!fields(row,marketKeys,["everywhere","source"],strict)||typeof row.dish!=="string"||
    row.dish.length>80||!/^\p{L}[\p{L}\p{M}\p{N}]*(?:[ .'-][\p{L}\p{M}\p{N}]+)*$/u.test(row.dish)||
    !number(row.searches,1.5,100)||!Array.isArray(row.parts)||row.parts.length!==3||
    !row.parts.every(v=>number(v,0,100))||row.parts[2]<1.5||Math.max(...row.parts.slice(0,2))<1.5||
    !number(row.of_peak,0.6,10)||(Object.hasOwn(row,"everywhere")&&typeof row.everywhere!=="boolean")||
    (Object.hasOwn(row,"source")&&!(row.source==="google"||(market==="KR"&&row.source==="datalab")))) return null;
  return project(row,[...marketKeys,"everywhere","source"]);
}
// The producer validates its known dish vocabulary before publishing. The
// service independently admits only the bounded trend fields; unknown historic
// metadata is never included in a public read. Invalid required evidence fails
// the entire feed, rather than silently treating a damaged report as empty.
function projection(data,today,strict) {
  if(!fields(data,common,["waiting"],strict)||data.schema_version!==1||!markets.includes(data.market)||
    !day(data.learned)||!day(data.expires)||data.learned>today||data.expires<today||
    Date.parse(data.expires)-Date.parse(data.learned)!==45*86400000||
    !Array.isArray(data.trends)||data.trends.length>MAX_ROWS||
    (Object.hasOwn(data,"waiting")&&(data.market!=="JP"||!Array.isArray(data.waiting)||data.waiting.length>MAX_ROWS))) return null;
  const trends=data.trends.map(row=>data.market==="JP"?japanese(row,false,strict):regional(row,data.market,strict));
  const waiting=data.waiting?.map(row=>japanese(row,true,strict))??[];
  if(trends.some(row=>row===null)||waiting.some(row=>row===null)||
    new Set([...trends,...waiting].map(row=>row.dish)).size!==trends.length+waiting.length) return null;
  return {...project(data,common),trends,...(Object.hasOwn(data,"waiting")?{waiting}:{})};
}
async function boundedBody(request) {
  const size=Number(request.headers.get("Content-Length")??Infinity);
  if(!Number.isSafeInteger(size)||size<1||size>MAX_BYTES||!request.body) return null;
  const out=new Uint8Array(size), reader=request.body.getReader();
  let offset=0;
  try {
    for(;;) {
      const {done,value}=await reader.read();
      if(done) break;
      if(value.byteLength>size-offset) { await reader.cancel(); return null; }
      out.set(value,offset);
      offset+=value.byteLength;
    }
    return offset===size?new TextDecoder("utf-8",{fatal:true}).decode(out):null;
  } catch { return null; }
  finally { reader.releaseLock(); }
}
export async function publishTrends(request,db,today) {
  const raw=await boundedBody(request);
  if(raw===null) return invalid();
  let data;
  try { data=projection(JSON.parse(raw),today,true); } catch { return invalid(); }
  if(!data) return invalid();
  const result=await db.prepare(`INSERT INTO food_trends VALUES (?,?,?,?)
    ON CONFLICT(market) DO UPDATE SET learned=excluded.learned,expires=excluded.expires,payload=excluded.payload
    WHERE excluded.learned>=food_trends.learned`)
    .bind(data.market,data.learned,data.expires,JSON.stringify(data)).run();
  return Response.json({market:data.market,updated:!!result.meta.changes});
}

export async function readTrends(db,market,today) {
  const row=await db.prepare("SELECT payload,learned,expires FROM food_trends WHERE market=? AND expires>=?")
    .bind(market.toUpperCase(),today).first();
  let data;
  if(row&&typeof row.payload==="string"&&new TextEncoder().encode(row.payload).length<=MAX_BYTES) {
    try { data=projection(JSON.parse(row.payload),today,false); } catch { /* Damaged or old unsupported payload. */ }
  }
  if(!data||data.market!==market.toUpperCase()||data.learned!==row.learned||data.expires!==row.expires)
    return Response.json({},{status:404,headers:{"Cache-Control":"no-store"}});
  // A cached response must not outlive its final Tokyo calendar day.
  return Response.json(data,{headers:{"Cache-Control":data.expires===today?"public, max-age=0, must-revalidate":"public, max-age=300"}});
}
