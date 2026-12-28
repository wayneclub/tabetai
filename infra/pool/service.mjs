// Trusted D1 binding only. Never pass a host query or private recommendation rows.
const key = "scope=?1 AND provider=?2 AND channel=?3 AND query_version=?4";
const allowed = "enabled=1 AND discovery=1 AND retention=1 AND membership=1 AND display=1 AND mixing=1";
const token = /^[a-zA-Z0-9_-]{1,48}$/;
function exact(input, fields) {
  if (!input || Object.keys(input).sort().join() !== fields.split(" ").sort().join())
    throw Error("unexpected public scope");
}
function id(value) {
  if (typeof value !== "string" || !token.test(value)) throw Error("bad public token");
  return value;
}
function positive(n) {
  if (!Number.isSafeInteger(n) || n <= 0) throw Error("bad bound");
  return n;
}
export function scope(q) {
  exact(q, "market area boundary category meal policy");
  return [id(q.market),id(q.area),positive(q.boundary),id(q.category),id(q.meal),positive(q.policy)].join("/");
}
function source(s) {
  exact(s,"provider channel version");
  return [id(s.provider),id(s.channel),positive(s.version)];
}
function validate(rows) {
  if (!Array.isArray(rows) || rows.length > 200) throw Error("invalid manifest");
  const seen = new Set();
  return rows.map((m,i) => {
    exact(m,"branch listing position");
    if (m.position !== i+1 || seen.has(id(m.listing))) throw Error("invalid position or listing");
    seen.add(m.listing);
    return [id(m.branch),m.listing];
  });
}
// Optional reviewed display projection. A membership grant alone is insufficient.
function projection(rows, cards) {
  if (!Array.isArray(cards) || cards.length !== rows.length || !cards.length || cards.length > 20)
    throw Error("invalid projection size");
  const text=JSON.stringify(cards);
  if (new TextEncoder().encode(text).length>64000) throw Error("oversize projection");
  for (const [i,card] of cards.entries()) {
    exact(card,"listing name url address cuisine rating reviews photo_url");
    if (card.listing!==rows[i].listing || !card.name || !card.cuisine ||
        ![card.name,card.address,card.cuisine].every(v=>typeof v==="string" && v.length<=512) ||
        ![card.url,...(card.photo_url===null?[]:[card.photo_url])].every(v=>{
          if(typeof v!=="string") return false;
          const u=new URL(v);
          return u.protocol==="https:" && !u.username && !u.password && !u.port && !u.hash && !u.search;
        }) || !(card.rating===null || Number.isFinite(card.rating) && card.rating>0 && card.rating<=5) ||
        !(card.reviews===null || Number.isSafeInteger(card.reviews) && card.reviews>=0))
      throw Error("invalid public card");
  }
  return text;
}

export class Pool {
  constructor(db, clock=()=>Math.floor(Date.now()/1000)) {
    this.db=db;
    this.clock=clock;
  }
  async read(q, slots, cursor=null) {
    const k=scope(q), now=this.clock();
    if (!slots.length || slots.length>24 || new Set(slots.map(s=>s.provider)).size!==slots.length)
      throw Error("one channel per provider required");
    const keys=slots.map(source);
    const sql=`WITH wanted AS (SELECT value v FROM json_each(?1))
      SELECT provider,channel,query_version,revision,generation,refresh_at,stop_at,stale,retry_at,
      CASE WHEN published_revision=revision AND stop_at>?3 AND (refresh_at>?3 OR stale=1)
           AND (members!='[]' OR (negative=1 AND refresh_at>?3)) THEN members END members
      FROM wanted CROSS JOIN pool_source WHERE scope=?2 AND provider=json_extract(v,'$[0]')
      AND channel=json_extract(v,'$[1]') AND query_version=json_extract(v,'$[2]')
      AND ${allowed} AND expires>?3`;
    const {results,meta}=await this.db.prepare(sql).bind(JSON.stringify(keys),k,now).all();
    const vector=[], states={}, branches=new Map(), jobs=[];
    for (const s of slots) {
      const r=results.find(x=>x.provider===s.provider);
      const rows=r?.members ? JSON.parse(r.members) : null;
      const state=!r ? "denied" : !rows ? "missing" : r.refresh_at<=now ? "stale" : rows.length ? "hit" : "empty";
      states[s.provider]=state;
      vector.push([...source(s),r?.revision,r?.generation,state]);
      if (r && (state==="missing" || state==="stale") && r.retry_at<=now) jobs.push({...s});
      for (const [branch,listing] of rows||[]) {
        if (!branches.has(branch)) branches.set(branch,[]);
        branches.get(branch).push([s.provider,listing]);
      }
    }
    const generation=JSON.stringify([k,vector]);
    if (cursor!==null && cursor!==generation) return {status:409};
    return {status:200,generation,states,jobs,branches:[...branches],rowsRead:meta.rows_read};
  }
  async lists(q,channel) {
    // A single D1 snapshot rechecks the grant and the complete generation.
    const now=this.clock();
    const {results}=await this.db.prepare(`SELECT provider, generation, refresh_at, cards
      FROM pool_source WHERE scope=?1 AND channel=?2 AND query_version=1 AND ${allowed}
      AND public_cards=1 AND published_revision=revision AND cards IS NOT NULL
      AND expires>?3 AND stop_at>?3 AND refresh_at>?3 LIMIT 24`)
      .bind(scope(q),id(channel),now).all();
    return results.map(r=>({provider:r.provider,generation:r.generation,
      until:r.refresh_at,rows:JSON.parse(r.cards)}));
  }
  async claim(q,s,seconds=30) {
    const args=[scope(q),...source(s)], now=this.clock();
    const row=await this.db.prepare(`UPDATE pool_source SET epoch=epoch+1,lease_until=?6
      WHERE ${key} AND ${allowed} AND expires>?5 AND retry_at<=?5 AND lease_until<=?5
      AND (published_revision IS NOT revision OR refresh_at<=?5 OR stop_at<=?5)
      AND (SELECT count(*) FROM pool_source WHERE lease_until>0 AND lease_until>?5)<12
      AND (SELECT count(*) FROM pool_source WHERE lease_until>0 AND lease_until>?5 AND provider=?2)<3
      AND (SELECT count(*) FROM pool_source WHERE lease_until>0 AND lease_until>?5
           AND provider=?2 AND channel=?3)<2
      RETURNING epoch,revision,generation,failures`).bind(...args,now,now+positive(seconds)).first();
    return row && Object.freeze({...row,args:Object.freeze(args)});
  }
  async publish(lease, reviewed, staged, ttl, lifetime) {
    const extra=Object.hasOwn(reviewed,"cards")?" cards":"";
    exact(reviewed,"args revision generation rows empty"+extra);
    exact(staged,"rows complete"+extra);
    const members=JSON.stringify(validate(staged.rows));
    if (staged.complete!==true || reviewed.revision!==lease.revision ||
        reviewed.generation!==lease.generation || JSON.stringify(reviewed.args)!==JSON.stringify(lease.args) ||
        members!==JSON.stringify(validate(reviewed.rows)) || reviewed.empty!==(members==="[]"))
      throw Error("unverified generation");
    const now=this.clock();
    const cards=extra ? projection(staged.rows,staged.cards) : null;
    if (extra && cards!==projection(reviewed.rows,reviewed.cards)) throw Error("projection mismatch");
    if (positive(ttl)>positive(lifetime)) throw Error("invalid lifetime");
    if (reviewed.empty) ttl=lifetime=Math.min(ttl,60);
    const result=await this.db.prepare(`UPDATE pool_source SET generation=generation+1,
      cards=?12,members=?9,published_revision=revision,refresh_at=min(?10,expires),stop_at=min(?11,expires),
      lease_until=0,retry_at=0,failures=0 WHERE ${key} AND ${allowed} AND epoch=?5 AND revision=?6
      AND generation=?7 AND lease_until>?8 AND expires>?8 AND (?9!='[]' OR negative=1) AND (?12 IS NULL OR public_cards=1)`)
      .bind(...lease.args,lease.epoch,lease.revision,lease.generation,now,members,now+ttl,now+lifetime,cards).run();
    return result.meta.changes===1;
  }
  async failed(lease,retryAfter=0) {
    const now=this.clock(), delay=Math.max(retryAfter,Math.min(600,2**lease.failures)+Math.floor(Math.random()*4));
    await this.db.prepare(`UPDATE pool_source SET failures=failures+1,lease_until=0,retry_at=?8
      WHERE ${key} AND epoch=?5 AND revision=?6 AND lease_until>?7`)
      .bind(...lease.args,lease.epoch,lease.revision,now,now+delay).run();
  }
  async withdraw(q,s) {
    await this.db.prepare(`UPDATE pool_source SET enabled=0,revision=revision+1,epoch=epoch+1,
      cards=NULL,members=NULL,lease_until=0,refresh_at=NULL,stop_at=NULL WHERE ${key}`).bind(scope(q),...source(s)).run();
  }
}

// Trusted background runner, never an HTTP input. Adapters and reviewers are independent.
export async function refresh(pool,q,slots,{load,review,parallel=3,budgetMs=2000,signal}) {
  const {jobs}=await pool.read(q,slots);
  const deadline=performance.now()+positive(budgetMs);
  const outcomes=new Map();
  const stop=AbortSignal.timeout(budgetMs);
  const abort=signal ? AbortSignal.any([signal,stop]) : stop;
  async function worker() {
    while(jobs.length) {
      const s=jobs.shift(), name=s.provider;
      if(abort.aborted || performance.now()>=deadline) {
        outcomes.set(name,"cancelled");
        continue;
      }
      const lease=await pool.claim(q,s);
      if(!lease) {
        outcomes.set(name,"coalesced");
        continue;
      }
      try {
        abort.throwIfAborted();
        const pending=(async()=>{
          const stage=await load(s,abort);
          abort.throwIfAborted();
          const proof=await review(lease,abort);
          return {stage,proof};
        })();
        let cancel;
        const cancelled=new Promise((_,reject)=>{
          cancel=()=>reject(Error("cancelled"));
          abort.addEventListener("abort",cancel,{once:true});
          if(abort.aborted) cancel();
        });
        const {stage,proof}=await Promise.race([pending,cancelled])
          .finally(()=>abort.removeEventListener("abort",cancel));
        if(abort.aborted || performance.now()>=deadline) throw Error("late");
        const ok=await pool.publish(lease,proof.manifest,stage,proof.ttl,proof.lifetime);
        outcomes.set(name,ok?"published":"superseded");
      } catch(error) {
        await pool.failed(lease,Number.isSafeInteger(error?.retryAfter)?error.retryAfter:0);
        outcomes.set(name,abort.aborted?"cancelled":"failed");
      }
    }
  }
  await Promise.all(Array.from({length:Math.min(positive(parallel),jobs.length)},worker));
  return Object.fromEntries(outcomes);
}
