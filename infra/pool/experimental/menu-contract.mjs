// Developer-only shared-menu contract. No Worker, network, persistent storage or real grants.
import {DatabaseSync} from "node:sqlite";
import {createHash, randomUUID} from "node:crypto";
import {gzipSync, gunzipSync} from "node:zlib";
import {types} from "node:util";

export const LIMITS=Object.freeze({
  items:1000,pages:30,decoded:2*1024*1024,compressed:256*1024,manifest:64*1024,
  leaseMs:120_000,objectBytes:64*1024*1024,objects:512
});
export const FIELDS=Object.freeze([
  "name_original","category_original","description_original","variant_original",
  "price","notes_original","source_provenance"
]);
const DERIVATIVE_FIELDS=FIELDS.filter(f=>!["price","source_provenance"].includes(f));
const SCOPE_FIELDS=["market","branch","provider","source","channel","book","daypart","timezone"];
const HEX=/^[0-9a-f]{64}$/, TOKEN=/^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}$/;
const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const hash=bytes=>createHash("sha256").update(bytes).digest("hex");
const etag=bytes=>'"'+hash(bytes)+'"';
const own=(value,key)=>Object.hasOwn(value,key);
function check(ok,message="invalid") {if(!ok)throw new Error(message);}
function exact(value,required,optional=[]) {
  check(value!==null&&typeof value==="object"&&!types.isProxy(value)&&!Array.isArray(value)&&
    [Object.prototype,null].includes(Object.getPrototypeOf(value)));
  check(Reflect.ownKeys(value).every(key=>typeof key==="string"&&
    (required.includes(key)||optional.includes(key))&&
    Object.getOwnPropertyDescriptor(value,key)?.enumerable&&
    own(Object.getOwnPropertyDescriptor(value,key),"value")));
  check(required.every(key=>own(value,key)));
}
function int(value,min=0,max=Number.MAX_SAFE_INTEGER) {
  check(Number.isSafeInteger(value)&&value>=min&&value<=max);return value;
}
function list(value,max) {
  check(Array.isArray(value)&&!types.isProxy(value)&&Object.getPrototypeOf(value)===Array.prototype&&value.length<=max&&
    Reflect.ownKeys(value).length===value.length+1);
  for(let i=0;i<value.length;i++)
    check(Object.getOwnPropertyDescriptor(value,String(i))?.enumerable&&
      own(Object.getOwnPropertyDescriptor(value,String(i)),"value"));
  return value;
}
function uniqueList(value,allowed,max=allowed.length) {
  list(value,max);check(value.every(v=>allowed.includes(v))&&new Set(value).size===value.length);
  return [...value].sort();
}
function token(value){check(typeof value==="string"&&TOKEN.test(value));return value;}
function digest(value){check(typeof value==="string"&&HEX.test(value));return value;}
function text(value,max=1024) {
  // No URLs, email addresses or controls in authored original text fields.
  check(typeof value==="string"&&value.trim().length>0&&
    Buffer.byteLength(value,"utf8")<=max&&
    !/[\u0000-\u001f\u007f-\u009f\uD800-\uDFFF]/u.test(value)&&
    !value.includes("://")&&!/mailto:/i.test(value)&&
    !(value.includes("@")&&/[^\s@]+@[^\s@]+\.[^\s@]+/.test(value)));
  return value;
}
function locale(value) {
  check(typeof value==="string"&&value.length<=35&&value!=="und");
  check(Intl.getCanonicalLocales(value)[0]===value);
  return value;
}
function fixtureUrl(value) {
  check(typeof value==="string"&&value.length<=512);
  const url=new URL(value);
  check(url.protocol==="https:"&&url.hostname.endsWith(".invalid")&&
    !url.username&&!url.password&&!url.port&&!url.search&&!url.hash&&
    url.href===value&&!value.includes("?")&&!value.includes("#")&&
    !/%(?:2f|5c|00|0d|0a)/i.test(value));
  return value;
}
function scopeOf(value) {
  exact(value,SCOPE_FIELDS);
  check(typeof value.market==="string"&&/^[A-Z]{2}$/.test(value.market));
  fixtureUrl(value.branch);fixtureUrl(value.source);
  for(const field of ["provider","channel","book","daypart"])token(value[field]);
  check(typeof value.timezone==="string"&&value.timezone.length<=64);
  new Intl.DateTimeFormat("en",{timeZone:value.timezone});
  return Object.fromEntries(SCOPE_FIELDS.map(k=>[k,value[k]]));
}
function sortJson(value) {
  if(Array.isArray(value))return value.map(sortJson);
  if(value!==null&&typeof value==="object")
    return Object.fromEntries(Object.keys(value).sort().map(k=>[k,sortJson(value[k])]));
  return value;
}
const canonical=value=>Buffer.from(JSON.stringify(sortJson(value))+"\n","utf8");
const keyOf=scope=>hash(canonical(scope));
function parseCanonical(bytes,max) {
  check(Buffer.isBuffer(bytes)&&bytes.length>0&&bytes.length<=max);
  const data=JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(bytes));
  check(canonical(data).equals(bytes),"noncanonical");
  return data;
}
function grantOf(value) {
  exact(value,["scope","revision","synthetic","branch_verified","valid_from","valid_until",
    "fresh_ms","stale_ms","retain","display","derivative"]);
  const scope=scopeOf(value.scope);
  int(value.revision,1);check(value.synthetic===true&&value.branch_verified===true);
  int(value.valid_from);int(value.valid_until,value.valid_from+1);
  int(value.fresh_ms,1,30*86400_000);int(value.stale_ms,0,30*86400_000);
  check(value.valid_until+value.fresh_ms+value.stale_ms<=Number.MAX_SAFE_INTEGER);
  const retain=uniqueList(value.retain,FIELDS),display=uniqueList(value.display,FIELDS);
  exact(value.derivative,["fields","locales"]);
  const fields=uniqueList(value.derivative.fields,DERIVATIVE_FIELDS);
  const locales=list(value.derivative.locales,20).map(locale).sort();
  check(new Set(locales).size===locales.length&&
    fields.every(f=>retain.includes(f)&&display.includes(f)));
  return {...value,scope,retain,display,derivative:{fields,locales}};
}
function pagesOf(value) {
  const ids=new Set();
  return list(value,LIMITS.pages).map(page=>{
    exact(page,["id","sha256"],["disposition"]);token(page.id);digest(page.sha256);
    if(own(page,"disposition"))check(["rows","empty","notes-only"].includes(page.disposition));
    check(!ids.has(page.id));ids.add(page.id);
    return {id:page.id,sha256:page.sha256,...(own(page,"disposition")?{disposition:page.disposition}:{})};
  });
}
class FieldDenied extends Error {}
function snapshotOf(value,scope,inventory,grant=null) {
  exact(value,["scope","source_locale","observed_at","pages","categories","items"],["notes_original","page_notes"]);
  check(keyOf(scopeOf(value.scope))===keyOf(scope),"wrong_scope");
  locale(value.source_locale);int(value.observed_at);
  const pages=pagesOf(value.pages);
  check(value.observed_at===inventory.observed_at&&
    canonical(pages).equals(canonical(inventory.pages)),"inventory_mismatch");
  const fields=new Set();let textBytes=0;
  function addField(field) {
    if(grant&&!canShare(grant,[field]))throw new FieldDenied("field_denied");
    fields.add(field);
  }
  function bounded(value,max) {
    text(value,max);textBytes+=Buffer.byteLength(JSON.stringify(value));
    check(textBytes<=LIMITS.decoded,"decoded_limit");
  }
  addField("source_provenance");
  const pageKinds=new Map(pages.map(p=>[p.id,p.disposition??"rows"])),
    coveredRows=new Set(),coveredNotes=new Set(),categoryIds=new Set(),itemIds=new Set();
  function notes(value) {
    list(value,64);check(value.length>0);
    addField("notes_original");
    for(const note of value)bounded(note,1024);
  }
  for(const category of list(value.categories,LIMITS.items)) {
    exact(category,["id","name_original"]);
    token(category.id);check(!categoryIds.has(category.id));categoryIds.add(category.id);
    addField("category_original");bounded(category.name_original,512);
  }
  for(const item of list(value.items,LIMITS.items)) {
    exact(item,["id","name_original","sources"],["category_id","description_original",
      "variant_original","price","notes_original"]);
    token(item.id);check(!itemIds.has(item.id));itemIds.add(item.id);
    addField("name_original");bounded(item.name_original,512);
    if(own(item,"category_id"))check(categoryIds.has(item.category_id));
    for(const field of ["description_original","variant_original"])if(own(item,field)){
      addField(field);bounded(item[field],field==="description_original"?2048:512);
    }
    if(own(item,"price")) {
      addField("price");exact(item.price,["text"],["currency","qualifier"]);
      bounded(item.price.text,256);
      if(own(item.price,"currency"))
        check(typeof item.price.currency==="string"&&/^[A-Z]{3}$/.test(item.price.currency));
      if(own(item.price,"qualifier"))bounded(item.price.qualifier,256);
    }
    if(own(item,"notes_original"))notes(item.notes_original);
    list(item.sources,LIMITS.pages);check(item.sources.length>0);
    const refs=new Set();
    for(const ref of item.sources){
      exact(ref,["page_id"]);check(pageKinds.get(ref.page_id)==="rows"&&!refs.has(ref.page_id));
      refs.add(ref.page_id);coveredRows.add(ref.page_id);
    }
  }
  if(own(value,"notes_original"))notes(value.notes_original);
  if(own(value,"page_notes")){
    list(value.page_notes,LIMITS.pages);check(value.page_notes.length>0);
    for(const entry of value.page_notes){
      exact(entry,["page_id","notes_original"]);
      check(["rows","notes-only"].includes(pageKinds.get(entry.page_id))&&!coveredNotes.has(entry.page_id));
      notes(entry.notes_original);coveredNotes.add(entry.page_id);
    }
  }
  // Digests alone do not attest that each independently declared page was read.
  for(const [id,kind] of pageKinds)check(kind==="rows"?coveredRows.has(id):
    kind==="notes-only"?coveredNotes.has(id):!coveredRows.has(id)&&!coveredNotes.has(id),"page_unaccounted");
  check(value.items.length>0?pages.length>0:
    value.categories.length===0&&!own(value,"notes_original"),"empty_unverified");
  const result=canonical(value);
  check(result.length<=LIMITS.decoded,"decoded_limit");
  return {bytes:result,fields:[...fields].sort()};
}
const canShare=(grant,fields)=>fields.every(f=>grant.retain.includes(f)&&grant.display.includes(f));
const objectKey=(scopeKey,grantRevision,revision,leaseId,digest)=>
  "menus/"+scopeKey+"/"+grantRevision+"/"+revision+"/"+leaseId+"/"+digest+".json.gz";
function manifestOf(value,scopeKey,grant) {
  exact(value,["schema_version","scope","grant_revision","revision","lease_id","observed_at",
    "fresh_until","expires_at","fields","pages","object"]);
  check(value.schema_version===1&&keyOf(scopeOf(value.scope))===scopeKey&&
    value.grant_revision===grant.revision);
  int(value.revision,1);check(typeof value.lease_id==="string"&&UUID.test(value.lease_id));
  int(value.observed_at,grant.valid_from,grant.valid_until-1);
  check(value.fresh_until===Math.min(grant.valid_until,value.observed_at+grant.fresh_ms)&&
    value.expires_at===Math.min(grant.valid_until,value.observed_at+grant.fresh_ms+grant.stale_ms));
  const fields=uniqueList(value.fields,FIELDS);check(canonical(fields).equals(canonical(value.fields)));
  check(fields.includes("source_provenance")&&canShare(grant,fields),"field_denied");
  pagesOf(value.pages);
  exact(value.object,["key","sha256","size","decoded_sha256","decoded_size"]);
  digest(value.object.sha256);digest(value.object.decoded_sha256);
  int(value.object.size,1,LIMITS.compressed);int(value.object.decoded_size,1,LIMITS.decoded);
  check(value.object.key===objectKey(scopeKey,value.grant_revision,value.revision,value.lease_id,value.object.sha256));
  return value;
}
const compress=bytes=>gzipSync(bytes,{level:6,mtime:0});
function verifiedSnapshot(body,manifest) {
  check(Buffer.isBuffer(body)&&body.length===manifest.object.size&&
    body.length<=LIMITS.compressed&&hash(body)===manifest.object.sha256,"compressed_integrity");
  const decoded=gunzipSync(body,{maxOutputLength:LIMITS.decoded});
  check(decoded.length===manifest.object.decoded_size&&hash(decoded)===manifest.object.decoded_sha256,
    "decoded_integrity");
  // Enforce the single deterministic gzip representation, not concatenated/trailing members.
  check(compress(decoded).equals(body),"gzip_representation");
  const snapshot=parseCanonical(decoded,LIMITS.decoded);
  const verified=snapshotOf(snapshot,manifest.scope,{observed_at:manifest.observed_at,pages:manifest.pages});
  check(canonical(verified.fields).equals(canonical(manifest.fields)),"manifest_fields");
  return snapshot;
}
const SCHEMA=`
CREATE TABLE IF NOT EXISTS menu_contract_grants(
  scope_key TEXT PRIMARY KEY,scope_json TEXT NOT NULL,revision INTEGER NOT NULL,
  revoked INTEGER NOT NULL,grant_json TEXT,failed_at INTEGER,
  observed_at INTEGER,inventory_sha256 TEXT
);
CREATE TABLE IF NOT EXISTS menu_contract_heads(
  scope_key TEXT PRIMARY KEY,grant_revision INTEGER NOT NULL,revision INTEGER NOT NULL,
  observed_at INTEGER NOT NULL,decoded_sha256 TEXT NOT NULL,
  manifest TEXT NOT NULL,checked_at INTEGER NOT NULL,check_status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS menu_contract_leases(
  scope_key TEXT PRIMARY KEY,token TEXT UNIQUE NOT NULL,grant_revision INTEGER NOT NULL,
  head_revision INTEGER NOT NULL,observed_at INTEGER NOT NULL,pages TEXT NOT NULL,
  issued_at INTEGER NOT NULL,expires_at INTEGER NOT NULL,claimed INTEGER NOT NULL
);
`;

// Immutable, private fictional object store. Copies prevent modification by callers.
export class MemoryObjects {
  #data=new Map();#bytes=0;
  constructor({maxBytes=LIMITS.objectBytes,maxObjects=LIMITS.objects}={}) {
    this.maxBytes=int(maxBytes,1,LIMITS.objectBytes);this.maxObjects=int(maxObjects,1,LIMITS.objects);
    this.counts={puts:0,gets:0,deletes:0};
  }
  get bytes(){return this.#bytes;}
  get size(){return this.#data.size;}
  async put(key,body) {
    this.counts.puts++;check(Buffer.isBuffer(body)&&body.length<=LIMITS.compressed);
    const current=this.#data.get(key);
    if(current){check(current.equals(body),"immutable_collision");return;}
    check(this.size<this.maxObjects&&this.bytes+body.length<=this.maxBytes,"object_capacity");
    this.#data.set(key,Buffer.from(body));this.#bytes+=body.length;
  }
  async get(key){this.counts.gets++;const found=this.#data.get(key);return found?Buffer.from(found):null;}
  async delete(key){
    this.counts.deletes++;const found=this.#data.get(key);
    if(found){this.#bytes-=found.length;this.#data.delete(key);}
  }
}

const outcome=(status,reason)=>({status,...(reason?{reason}:{})});
export class MenuPool {
  constructor({db=new DatabaseSync(":memory:"),objects=new MemoryObjects(),clock=Date.now}={}) {
    this.db=db;this.objects=objects;this.clock=clock;db.exec(SCHEMA);
  }
  #now(){return int(this.clock());}
  #first(sql,...args){return this.db.prepare(sql).get(...args);}
  #run(sql,...args){return this.db.prepare(sql).run(...args);}
  #tx(fn) {
    this.db.exec("BEGIN IMMEDIATE");
    try{const result=fn();this.db.exec("COMMIT");return result;}
    catch(error){this.db.exec("ROLLBACK");throw error;}
  }
  #grant(key,now) {
    const row=this.#first("SELECT * FROM menu_contract_grants WHERE scope_key=?",key);
    if(!row||row.revoked||typeof row.grant_json!=="string")return null;
    const parsed=parseCanonical(Buffer.from(row.grant_json),LIMITS.manifest);
    const grant=grantOf(parsed);
    check(row.revision===grant.revision&&keyOf(grant.scope)===key&&
      canonical(grant.scope).toString()===row.scope_json);
    return now>=grant.valid_from&&now<grant.valid_until?grant:null;
  }
  #head(key){return this.#first("SELECT * FROM menu_contract_heads WHERE scope_key=?",key);}
  #manifest(head,key,grant) {
    check(head?.grant_revision===grant.revision&&typeof head.manifest==="string");
    const bytes=Buffer.from(head.manifest);
    const manifest=manifestOf(parseCanonical(bytes,LIMITS.manifest),key,grant);
    check(head.revision===manifest.revision&&head.observed_at===manifest.observed_at&&
      head.decoded_sha256===manifest.object.decoded_sha256&&["complete","partial","failed","changed"].includes(head.check_status));
    int(head.checked_at,manifest.observed_at);
    return {manifest,bytes};
  }
  setGrant(value) {
    try {
      const grant=grantOf(value),key=keyOf(grant.scope),json=canonical(grant);
      check(json.length<=LIMITS.manifest);
      return this.#tx(()=>{
        const old=this.#first("SELECT revision FROM menu_contract_grants WHERE scope_key=?",key);
        if(old&&grant.revision<=old.revision)return outcome("rejected","grant_revision");
        this.#run(`INSERT INTO menu_contract_grants VALUES(?,?,?,0,?,NULL,NULL,NULL)
          ON CONFLICT(scope_key) DO UPDATE SET scope_json=excluded.scope_json,
          revision=excluded.revision,revoked=0,grant_json=excluded.grant_json`,
          key,canonical(grant.scope).toString(),grant.revision,json.toString());
        this.#run("DELETE FROM menu_contract_leases WHERE scope_key=?",key);
        return outcome("granted");
      });
    }catch{return outcome("rejected","invalid_grant");}
  }
  revoke(value,revision) {
    try {
      const scope=scopeOf(value),key=keyOf(scope);int(revision,1);
      return this.#tx(()=>{
        const old=this.#first("SELECT revision FROM menu_contract_grants WHERE scope_key=?",key);
        if(old&&revision<old.revision)return outcome("rejected","grant_revision");
        this.#run(`INSERT INTO menu_contract_grants VALUES(?,?,?,1,NULL,NULL,NULL,NULL)
          ON CONFLICT(scope_key) DO UPDATE SET revision=excluded.revision,revoked=1,grant_json=NULL`,
          key,canonical(scope).toString(),revision);
        this.#run("DELETE FROM menu_contract_leases WHERE scope_key=?",key);
        // The tombstone is authoritative. The old pointer is inaccessible at this grant revision.
        return outcome("revoked");
      });
    }catch{return outcome("rejected","invalid_scope");}
  }
  #checkFailure(key,grant,now,status) {
    this.#run(`UPDATE menu_contract_heads SET checked_at=MAX(checked_at,?),check_status=?
      WHERE scope_key=? AND grant_revision=?`,now,status,key,grant.revision);
    this.#run(`UPDATE menu_contract_grants SET failed_at=MAX(COALESCE(failed_at,0),?)
      WHERE scope_key=? AND revision=? AND revoked=0`,now,key,grant.revision);
    this.#run("DELETE FROM menu_contract_leases WHERE scope_key=?",key);
  }
  begin(value,inventory) {
    try {
      const scope=scopeOf(value),key=keyOf(scope),now=this.#now();
      return this.#tx(()=>{
        const grant=this.#grant(key,now);
        if(!grant)return outcome("denied","grant");
        if(!canShare(grant,["source_provenance"]))return outcome("denied","field_denied");
        check(inventory&&!types.isProxy(inventory));
        const status=Object.getOwnPropertyDescriptor(inventory,"status")?.value;
        if(status==="partial"||status==="failed") {
          exact(inventory,["status"]);
          this.#checkFailure(key,grant,now,inventory.status);return outcome(inventory.status,"source_check");
        }
        exact(inventory,["observed_at","pages"]);
        const pages=pagesOf(inventory.pages),observed=int(inventory.observed_at,grant.valid_from,now);
        check(now<observed+grant.fresh_ms,"observation_expired");
        const pageHash=hash(canonical(pages));
        const watermark=this.#first("SELECT failed_at,observed_at,inventory_sha256 FROM menu_contract_grants WHERE scope_key=?",key);
        if(watermark.failed_at!==null)check(observed>int(watermark.failed_at),"observation_replay");
        if(watermark.observed_at!==null){
          int(watermark.observed_at);digest(watermark.inventory_sha256);
          check(observed>=watermark.observed_at&&
            (observed!==watermark.observed_at||pageHash===watermark.inventory_sha256),"observation_replay");
        }
        const head=this.#head(key);
        if(head) {
          int(head.observed_at);digest(head.decoded_sha256);
          check(observed>=head.observed_at&&now>=head.checked_at&&
            (!["partial","failed"].includes(head.check_status)||observed>head.checked_at),"observation_replay");
          if(head.grant_revision===grant.revision){
            const current=this.#manifest(head,key,grant).manifest;
            if(pageHash!==hash(canonical(current.pages)))
              this.#run("UPDATE menu_contract_heads SET checked_at=MAX(checked_at,?),check_status='changed' WHERE scope_key=?",
                observed,key);
          }
        }
        const pending=this.#first("SELECT * FROM menu_contract_leases WHERE scope_key=?",key);
        if(pending) {
          check(now>=pending.issued_at&&observed>=pending.observed_at,"observation_replay");
          if(observed===pending.observed_at)check(canonical(pages).toString()===pending.pages,"inventory_conflict");
        }
        const lease=randomUUID(),previous=head?.revision??0;
        this.#run("UPDATE menu_contract_grants SET observed_at=?,inventory_sha256=? WHERE scope_key=? AND revision=?",
          observed,pageHash,key,grant.revision);
        this.#run(`INSERT INTO menu_contract_leases VALUES(?,?,?,?,?,?,?,?,0)
          ON CONFLICT(scope_key) DO UPDATE SET token=excluded.token,grant_revision=excluded.grant_revision,
          head_revision=excluded.head_revision,observed_at=excluded.observed_at,pages=excluded.pages,
          issued_at=excluded.issued_at,expires_at=excluded.expires_at,claimed=0`,key,lease,grant.revision,previous,observed,
          canonical(pages).toString(),now,Math.min(now+LIMITS.leaseMs,grant.valid_until,observed+grant.fresh_ms));
        return {status:"leased",lease};
      });
    }catch{return outcome("rejected","invalid_inventory");}
  }
  #fence(token,now) {
    if(typeof token!=="string"||!UUID.test(token))return null;
    const lease=this.#first("SELECT * FROM menu_contract_leases WHERE token=?",token);
    if(!lease||now<lease.issued_at||now>=lease.expires_at)return null;
    const grant=this.#grant(lease.scope_key,now);
    if(!grant||lease.grant_revision!==grant.revision)return null;
    const head=this.#head(lease.scope_key);
    if((head?.revision??0)!==lease.head_revision||head&&now<head.checked_at)return null;
    return {lease,grant,head,key:lease.scope_key};
  }
  #failed(token,status,reason) {
    try{return this.#tx(()=>{
      const now=this.#now(),fence=this.#fence(token,now);
      if(!fence||fence.lease.claimed!==1)return outcome("superseded","lease");
      this.#checkFailure(fence.key,fence.grant,now,status);
      return outcome(status,reason);
    });}catch{return outcome("failed","metadata");}
  }
  async publish(token,result) {
    let staged=null,activated=false,oldKey=null,ownsLease=false;
    try {
      const fence=this.#tx(()=>{
        const current=this.#fence(token,this.#now());
        if(!current||current.lease.claimed!==0)return null;
        const claimed=this.#run("UPDATE menu_contract_leases SET claimed=1 WHERE token=? AND claimed=0",token);
        return claimed.changes===1?current:null;
      });
      if(!fence)return outcome("superseded","lease");
      ownsLease=true;
      const {lease,grant,key,head}=fence;
      check(result&&!types.isProxy(result));
      const status=Object.getOwnPropertyDescriptor(result,"status")?.value;
      if(status==="partial"||status==="failed") {
        exact(result,["status"]);return this.#failed(token,result.status,"source_check");
      }
      exact(result,["status","snapshot"]);check(result.status==="complete");
      const inventory={observed_at:lease.observed_at,pages:pagesOf(parseCanonical(Buffer.from(lease.pages),LIMITS.manifest))};
      const verified=snapshotOf(result.snapshot,grant.scope,inventory,grant);
      if(head&&inventory.observed_at===head.observed_at&&
        hash(verified.bytes)!==head.decoded_sha256)return this.#failed(token,"failed","observation_conflict");
      const old=head?.grant_revision===grant.revision?this.#manifest(head,key,grant):null;
      if(old&&inventory.observed_at===old.manifest.observed_at) {
        // Re-check the previous object; identical observed data cannot refresh missing/corrupt storage.
        const body=await this.objects.get(old.manifest.object.key);
        if(!this.#fence(token,this.#now()))return outcome("superseded","lease");
        verifiedSnapshot(body,old.manifest);
        return this.#tx(()=>{
          const current=this.#fence(token,this.#now());
          if(!current)return outcome("superseded","lease");
          // A replay of the same observation cannot clear a later failed freshness check.
          this.#run("DELETE FROM menu_contract_leases WHERE token=?",token);
          return {status:"unchanged",revision:head.revision,etag:etag(old.bytes)};
        });
      }
      const body=compress(verified.bytes);
      check(body.length<=LIMITS.compressed,"compressed_limit");
      const revision=int(lease.head_revision+1,1),compressedSha=hash(body);
      const manifest={schema_version:1,scope:grant.scope,grant_revision:grant.revision,revision,
        lease_id:token,observed_at:inventory.observed_at,
        fresh_until:Math.min(grant.valid_until,inventory.observed_at+grant.fresh_ms),
        expires_at:Math.min(grant.valid_until,inventory.observed_at+grant.fresh_ms+grant.stale_ms),
        fields:verified.fields,pages:inventory.pages,
        object:{key:objectKey(key,grant.revision,revision,token,compressedSha),sha256:compressedSha,
          size:body.length,decoded_sha256:hash(verified.bytes),decoded_size:verified.bytes.length}};
      manifestOf(manifest,key,grant);
      const manifestBytes=canonical(manifest);check(manifestBytes.length<=LIMITS.manifest,"manifest_limit");
      if(!this.#fence(token,this.#now()))return outcome("superseded","lease");
      staged=manifest.object.key;
      await this.objects.put(staged,body);
      if(!this.#fence(token,this.#now()))return outcome("superseded","lease");
      const stored=await this.objects.get(staged);
      if(!this.#fence(token,this.#now()))return outcome("superseded","lease");
      verifiedSnapshot(stored,manifest);
      const published=this.#tx(()=>{
        const current=this.#fence(token,this.#now());
        if(!current)return outcome("superseded","lease");
        const checkedAt=this.#now();
        if(current.head){
          // Only exact prototype-owned object paths are cleanup candidates, including old grant revisions.
          try {
            const oldManifest=parseCanonical(Buffer.from(current.head.manifest),LIMITS.manifest);
            if(keyOf(scopeOf(oldManifest.scope))===key&&oldManifest.grant_revision===current.head.grant_revision&&
              oldManifest.revision===current.head.revision&&UUID.test(oldManifest.lease_id)&&
              HEX.test(oldManifest.object.sha256)&&oldManifest.object.key===
                objectKey(key,oldManifest.grant_revision,oldManifest.revision,oldManifest.lease_id,oldManifest.object.sha256))
              oldKey=oldManifest.object.key;
          }catch{/* Unknown/corrupt metadata is never a deletion target. */}
          const changed=this.#run(`UPDATE menu_contract_heads SET grant_revision=?,revision=?,observed_at=?,decoded_sha256=?,manifest=?,
            checked_at=?,check_status='complete' WHERE scope_key=? AND revision=?`,
            grant.revision,revision,inventory.observed_at,manifest.object.decoded_sha256,manifestBytes.toString(),checkedAt,key,lease.head_revision);
          if(changed.changes!==1)return outcome("superseded","cas");
        }else{
          this.#run("INSERT INTO menu_contract_heads VALUES(?,?,?,?,?,?,?,'complete')",
            key,grant.revision,revision,inventory.observed_at,manifest.object.decoded_sha256,manifestBytes.toString(),checkedAt);
        }
        this.#run("DELETE FROM menu_contract_leases WHERE token=?",token);
        return {status:"published",revision,etag:etag(manifestBytes)};
      });
      activated=published.status==="published";
      if(activated&&oldKey&&oldKey!==staged)try{await this.objects.delete(oldKey);}catch{/* bounded orphan */}
      return published;
    }catch(error){
      if(!ownsLease)return outcome("failed","metadata");
      if(error instanceof FieldDenied){
        this.#failed(token,"failed","field_denied");return outcome("denied","field_denied");
      }
      return this.#failed(token,"failed","validation_or_storage");
    }
    finally {
      if(staged&&!activated)try{await this.objects.delete(staged);}catch{/* bounded orphan */}
    }
  }
  async read(value,options={}) {
    try {
      const scope=scopeOf(value),key=keyOf(scope),now=this.#now(),grant=this.#grant(key,now);
      if(!grant)return outcome("denied","grant");
      exact(options,[],["ifNoneMatch","targetLocale","fields"]);
      if(own(options,"ifNoneMatch"))
        check(typeof options.ifNoneMatch==="string"&&options.ifNoneMatch.length<=128);
      let derivative;
      if(own(options,"targetLocale")||own(options,"fields")) {
        let targetLocale,fields;
        try{targetLocale=locale(options.targetLocale);fields=uniqueList(options.fields,DERIVATIVE_FIELDS);}
        catch{return outcome("denied","derivative");}
        if(!fields.length||!grant.derivative.locales.includes(targetLocale)||
          !fields.every(f=>grant.derivative.fields.includes(f)))
          return outcome("denied","derivative");
        derivative={targetLocale,fields};
      }
      const head=this.#head(key);
      if(!head||head.grant_revision!==grant.revision)return outcome("unavailable","no_head");
      const {manifest,bytes}=this.#manifest(head,key,grant);
      if(derivative&&!derivative.fields.every(f=>manifest.fields.includes(f)))
        return outcome("unavailable","derivative_field_absent");
      function freshness(row,time) {
        if(time<manifest.observed_at||time<row.checked_at||time>=manifest.expires_at)return null;
        if(row.check_status==="complete"&&time<manifest.fresh_until)return "fresh";
        return grant.stale_ms>0?"stale":null;
      }
      if(!freshness(head,now))return outcome("unavailable","expired_or_unconfirmed");
      const body=await this.objects.get(manifest.object.key);
      // Check the revocation and head fence before inspecting retrieved bytes.
      const currentNow=this.#now(),currentGrant=this.#grant(key,currentNow);
      if(!currentGrant||currentGrant.revision!==grant.revision)return outcome("denied","grant_changed");
      const current=this.#head(key);
      if(!current||current.manifest!==head.manifest||current.grant_revision!==grant.revision||
        current.revision!==head.revision)return outcome("unavailable","head_changed");
      this.#manifest(current,key,currentGrant);
      const status=freshness(current,currentNow);
      if(!status)return outcome("unavailable","expired_or_unconfirmed");
      const snapshot=verifiedSnapshot(body,manifest),tag=etag(bytes);
      const common={etag:tag,observed_at:manifest.observed_at,checked_at:current.checked_at,
        fresh_until:manifest.fresh_until,expires_at:manifest.expires_at,...(derivative?{derivative}:{})};
      if(status==="fresh"&&options.ifNoneMatch===tag)return {status:"not_modified",...common};
      return {status,snapshot,...common};
    }catch{return outcome("unavailable","validation_or_storage");}
  }
}
