import manifest from "./manifest.json" with {type:"json"};

const rules={
  "寿司": /^(?:握り寿司|寿司|鮨|sushi)$/i,
  "ラーメン": /^(?:ラーメン|らーめん|ramen)$/i,
  "焼鳥": /^(?:焼鳥|焼き鳥|やきとり|yakitori)$/i,
  burger: /^(?:hamburger|cheeseburger|burger|smash burger)$/i,
  "滷肉飯": /^(?:[滷魯卤鲁]肉[飯饭]|braised pork rice)$/i,
  "點心": /^(?:點心|点心|dim sum)$/i,
  "Hainanese chicken rice": /^(?:Hainanese chicken rice|海南[雞鸡][飯饭])$/i,
  "ผัดไทย": /^(?:ผัดไทย|pad thai|phad thai)$/i,
  "crêpe": /^cr[eê]pe$/i,
  "fish and chips": /^fish (?:and|&) chips$/i,
  brunch: /^brunch$/i,
  pizza: /^pizza$/i,
  tapas: /^tapas$/i,
  "北京烤鸭": /^(?:北京烤[鸭鴨]|peking duck)$/i,
  "삼계탕": /삼계탕|[蔘參参][雞鸡][湯汤]|samgyetang/i,
  "떡볶이": /떡볶이|炒年糕|tteokbokki/i,
  "아이스 아메리카노": /아이스 *(?:카페 *)?아메리카노|\biced americano\b|冰美式/i,
  "아이스 카페라떼": /아이스 *(?:카페 *)?라떼|\biced (?:caff[eé] )?latte\b|冰拿[鐵铁]/i,
  "바닐라 라떼": /바닐라 *(?:빈 *)?(?:카페 *)?라떼|vanilla (?:bean )?latte|香草拿[鐵铁]/i,
  "아인슈페너": /아인슈페너|einsp[aä]nner|[維维]也[納纳]奶油咖啡/i,
  "牛肉麵": /牛肉[麵面]|beef noodle soup/i,
  "珍珠奶茶": /珍珠奶茶|bubble tea|(?:boba|pearl) milk tea/i,
  "鹽酥雞": /[鹽鹹盐咸]酥[雞鸡]|popcorn chicken/i,
  steak: /\b(?:rib|sirloin|hanger|strip|flank|filet) steak\b|\bsteak[ -]frites\b/i,
  milkshake: /\bmilk ?shake\b|vanilla shake/i,
  "Buffalo wings": /\bbuffalo (?:chicken )?wings\b/i,
  poutine: /\bpoutine\b/i
};
const unsuitable=/[<>\x00-\x1f]|https?:|tartare|sandwich|flavou?r|sauce|seasoning|latte art|cake|toast|pizza|cookie|ice cream|蛋糕|餅乾|冰淇淋|케이크|빙수|아이스크림|소스|맛 과자|不含|停售|sold out|품절/i;

// Check the context immediately around the dish, not an unrelated
// negation (for example a drink with no sugar).
const noDish=/(?:\b(?:no|not|without)|不(?:提供|供應|供应)|暫停供應|暂停供应|沒有|没有)\s*[:：-]?\s*$/i;
const noService=/^\s*[:：(-]?\s*(?:not available\b|unavailable\b|不供應|不供应|不提供|暫停供應|暂停供应|없음|판매\s*종료|미판매|제공\s*안\s*함)/i;
const flavoredProduct=/^\s*(?:(?:風味|风味|口味|味)(?:\s*(?:洋芋片|薯片|餅乾|饼干|零食|糖果|調味料|调味料|醬|酱)|\s*$)|(?:맛|풍미)\s*(?:젤리|사탕|과자|칩))/;

function acceptableTitle(term,title) {
  if(typeof title!=="string" || title.length>120 ||
     (unsuitable.test(title) && !(term==="pizza" && /^pizza$/i.test(title)))) return false;
  const hit=rules[term]?.exec(title);
  if(!hit) return false;
  const suffix=title.slice(hit.index+hit[0].length);
  return !noDish.test(title.slice(0,hit.index)) && !noService.test(suffix) && !flavoredProduct.test(suffix);
}

function current(entries,day) {
  return Object.fromEntries(Object.entries(entries).filter(([path,item])=>{
    const age=Date.parse(day)-Date.parse(item.day);
    return age>=0 && age<7*86400000 && acceptableTitle(path.split("/").at(-1),item.title);
  }));
}

export function evaluate(report,old,input) {
  const {verified,missing,day}=input;
  if(day!==report.day || !Array.isArray(missing) || !verified || typeof verified!=="object" ||
     Object.keys(verified).length+missing.length>100 || missing.some(k=>!old[k] || verified[k])) return null;
  const active=current(old,day);
  const entries={...active};
  const metrics={};
  const accepted=new Set();
  const affected=[];
  let agrees=true;
  for(const label of manifest.cases) {
    const row=report.quality[label];
    const [market,term,action]=label.split("/");
    if(!row || row.error) continue;
    const metric=metrics[market+"/"+action]??={before:0,after:0,slots:0};
    const base=[metric.before,metric.after];
    metric.slots+=5;
    metric.before+=row.menu_titles;
    metric.after+=row.menu_titles;
    const seen=new Set();
    for(const place of row.branches??[]) {
      const key=place.branch+"/"+term;
      const provider=place.branch.split("/")[1];
      if(seen.has(key) || place.title || place.protected) continue;
      seen.add(key);
      if(active[key]) metric.before++;
      const title=verified[key];
      if(!missing.includes(key) && report.providers[provider]==="ok" && manifest.providers.includes(provider) &&
          acceptableTitle(term,title)) {
        entries[key]={title,day};
        accepted.add(key);
      }
      if(missing.includes(key)) delete entries[key];
      if(entries[key]) metric.after++;
    }
    const pair=input.paired?.[label];
    if(!pair || pair[0]!==metric.before-base[0] || pair[1]!==metric.after-base[1]) agrees=false;
  }
  // Recheck a previously served branch even if it left today's top five.
  for(const key of Object.keys(active)) {
    if(missing.includes(key)) {
      delete entries[key];
      affected.push(key);
    }
  }
  const values=Object.values(metrics);
  const worse=values.some(m=>m.after<m.before);
  const better=values.some(m=>m.after>m.before);
  const complete=manifest.cases.every(k=>report.quality[k] && !report.quality[k].error);
  let decision="hold";
  let next=active;
  if(affected.length || worse) {
    // Remove invalidated observations without reintroducing earlier withdrawals.
    next={...active};
    for(const k of affected) delete next[k];
    decision="rollback";
  } else if(complete && agrees && better && Object.keys(entries).length<=250) {
    next=entries;
    decision="publish";
  } else {
    for(const k of accepted) if(active[k]?.title===entries[k].title) next[k]=entries[k];
  }
  return {decision,entries:next,evaluation:{metrics,affected,complete,agrees,verified:accepted.size,
    reads:input.reads,coverage:input.coverage}};
}

export async function latest(db) {
  const row=await db.prepare("SELECT * FROM learning_release ORDER BY revision DESC LIMIT 1").first();
  return row?{...row,entries:JSON.parse(row.entries),evaluation:JSON.parse(row.evaluation)}:{revision:0,entries:{}};
}

export async function release(path,db,day,input) {
  const old=await latest(db);
  if(path==="/menus") return Response.json({schema:1,revision:old.revision,entries:current(old.entries,day)},
    {headers:{"Cache-Control":"public, max-age=120"}});
  if(path==="/learning") return Response.json({revision:old.revision,day:old.day,decision:old.decision,
    count:Object.keys(current(old.entries,day)).length,metrics:old.evaluation?.metrics});
  const row=await db.prepare("SELECT report FROM daily WHERE day=? AND completed IS NOT NULL").bind(day).first();
  if(path==="/simulate-withdrawal" && row && old.day===day) {
    const keys=Object.keys(old.entries);
    if(!keys.length) return Response.json({empty:true});
    const simulated=evaluate({day,...JSON.parse(row.report)},old.entries,
      {day,verified:{},missing:[keys[0]]});
    return Response.json({dryRun:true,revision:old.revision,decision:simulated.decision,
      before:keys.length,after:Object.keys(simulated.entries).length});
  }
  if(!row || old.day===day) return Response.json({pending:false,revision:old.revision});
  const report={day,...JSON.parse(row.report)};
  if(path==="/study") return Response.json({revision:old.revision,active:current(old.entries,day),report});
  if(input.revision!==old.revision) return Response.json({error:"stale revision"},{status:409});
  const candidate=evaluate(report,old.entries,input);
  if(!candidate || JSON.stringify(candidate.evaluation).length>30000)
    return Response.json({error:"invalid candidate"},{status:400});
  const result=await db.prepare(`INSERT OR IGNORE INTO learning_release(day,decision,entries,evaluation)
    SELECT ?,?,?,? WHERE (SELECT coalesce(max(revision),0) FROM learning_release)=? RETURNING revision`)
    .bind(day,candidate.decision,JSON.stringify(candidate.entries),JSON.stringify(candidate.evaluation),old.revision).first();
  if(!result) return Response.json({error:"concurrent update"},{status:409});
  return Response.json({revision:result.revision,decision:candidate.decision,metrics:candidate.evaluation.metrics});
}
