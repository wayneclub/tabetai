// Only group-owned pages, exact branch links and broad public geography.
export const expansion=[
  {origin:"https://www.bellinicaffe.com.tw/",brand:"Bellini Caffe",company:"-LnvS5OUHl9ZVr6j1hiN",tenant:"1",food:"Italian"},
  {origin:"https://www.molino.com.tw/",brand:"MOLINO",company:"-LHl1yzia2ZPpdBjalop",tenant:"2a466",food:"Italian"},
  {origin:"https://www.wangsteak.com.tw/store.php?area=1",brand:"王品牛排",company:"-MaSqx3P-coHdoIMveEZ",food:"Steak",layout:"card"},
  {origin:"https://www.steakinn.com.tw/",brand:"雅室牛排",company:"-NE_n348458BzzMy0ne9",food:"Steak",layout:"district"}
];
export const feeds=[
  {slot:5,origin:"https://www.bellinipasta.com.tw/",brand:"BELLINI Pasta Pasta",company:"-Kjs-HcWr46kJ4XVkjtK",food:"Italian"},
  {slot:2,origin:"https://www.mo-mo.com.tw/",brand:"Mo-Mo-Paradise",company:"-KlcGro3QpVV0OQ_gRcI",food:"Shabu-shabu"},
  {slot:3,origin:"https://www.keioplaza.co.jp/restaurant/",area:"JP/shinjuku",prefix:"keioplaza-"},
  {slot:4,origin:"https://jrwest-hotels.jp/granvia-kyoto/restaurant/",area:"JP/kyoto",prefix:"granvia-kyoto-"},
  {slot:1,origin:"https://www.fourseasons.com/seoul/dining/",area:"KR/seoul",prefix:"four-seasons-hotel-seoul-"}
];
const cities={"台北市":"taipei","新北市":"new_taipei","台中市":"taichung","台南市":"tainan",
  "高雄市":"kaohsiung","新竹市":"hsinchu","桃園市":"taoyuan","嘉義市":"chiayi"};

export function locations(feed,html,fallback=false) {
  if(fallback && feed.area==="KR/seoul") return localizedSeoul(feed,html);
  const {origin,company,brand,area,prefix}=feed;
  const found=new Map();
  function add(region,provider,id,url,name,cuisine) {
    if(!region || !name || !cuisine || name.length>90 || /[<>\x00-\x1f]/.test(name+cuisine)) return;
    const listing="asia-"+provider+"-"+id;
    const row={listing,origin,url,name,cuisine,provider,scope:region+"/1/all/any/1"};
    if(found.has(listing) && JSON.stringify(found.get(listing))!==JSON.stringify(row)) throw Error("ambiguous branch");
    found.set(listing,row);
  }
  html=html.replace(/<!--[\s\S]*?-->/g,"").replace(/<(script|style)\b[^>]*>[\s\S]*?<\/\1>/gi,"");
  if(feed.layout==="card") {
    for(const card of html.split('<div class="card" data-aost>').slice(1)) {
      const name=/<div class="title">([^<]{2,40}店)<\/div>/.exec(card)?.[1];
      const city=cities[/<p>([^<]{2}市)[^<]+<\/p>/.exec(card)?.[1]?.replace("臺","台")];
      const links=[...card.matchAll(/\shref="(https:\/\/inline\.app\/booking\/([-\w]+):inline-live-2\/([-\w]{20}))(?:\?[^"]*)?"/g)];
      if(city && name && links.length===1 && links[0][2]===company)
        add("TW/"+city,"inline",links[0][3],links[0][1],brand+" "+name,feed.food);
    }
  } else if(feed.layout==="district") {
    const zones={"仁愛圓環店":"taipei","大直旗艦店":"taipei","桃園藝文店":"taoyuan","台中七期店":"taichung"};
    for(const [,url,owner,id,label] of html.matchAll(/<a href="(https:\/\/inline\.app\/booking\/([-\w]+):inline-live-1\/([-\w]{20}))"[^>]*>([^<]+)<\/a>/g))
      if(owner===company && Object.hasOwn(zones,label))
        add("TW/"+zones[label],"inline",id,url,brand+" "+label,feed.food);
  } else if(company) {
    for(const chunk of html.split('<article class="store-item"').slice(1)) {
      const card=chunk.split("</article>")[0];
      const city=cities[/store-address">([^<]{3})/.exec(card)?.[1].replace("臺","台")];
      const name=/store-name">([^<]{2,50})<\/h4>/.exec(card)?.[1];
      const links=[...card.matchAll(/href="(https:\/\/inline\.app\/booking\/([-\w]+):inline-live-([a-z0-9]+)\/([-\w]{20}))(?:\?[^"]*)?"/g)];
      if(city && name && links.length===1 && links[0][2]===company && links[0][3]===(feed.tenant||"humaxasia"))
        add("TW/"+city,"inline",links[0][4],links[0][1],brand+" "+name,feed.food);
    }
  } else {
    const seoul=area==="KR/seoul";
    const cards=seoul?html.split('<div class="AnimatedCardCarousel-Card-body">').slice(1):[html];
    const options=new Map([...html.matchAll(/<option value="([a-z0-9-]+)"(?: checked)?>([^<]+)<\/option>/g)].map(m=>[m[1],m[2]]));
    for(const card of cards) {
      for(const [,url,id,label] of card.matchAll(/href="(https:\/\/www\.tablecheck\.com\/(?:en\/)?shops\/([a-z0-9-]+)\/reserve)"[^>]*>([\s\S]{0,700}?)<\/a>/g)) {
        if(!id.startsWith(prefix) || /takeout|pickup|gift|event|voucher|delivery/.test(id)) continue;
        if(seoul) {
          const name=/heading--title[^>]*>([^<]+)<\/h3>/.exec(card)?.[1];
          const food=/heading--eyebrow[^>]*>([^<]+)<\/p>/.exec(card)?.[1]?.split(",")[0];
          if(name?.toLowerCase().replace(/[^a-z0-9]+/g,"-").replace(/-$/,"")===id.slice(prefix.length))
            add(area,"tablecheck",id,url,name,food);
        } else {
          const match=/^([^〈]*)〈([^〉]+)〉$/.exec(label.replace("<br>","")) ||
            /^([^ ]+) (.+)$/.exec(options.get(id) || "");
          if(match && !/期間限定|ゲストハウス/.test(match[1])) add(area,"tablecheck",id,url,match[2],match[1]);
        }
      }
    }
  }
  return [...found.values()];
}

// The Korean page localizes both labels and link paths. Reconcile only known
// shop IDs with the English listing, never infer an identity from a translation.
const seoulShops=[
  ["akira-back","Akira Back","Japanese fusion"],
  ["boccalino","Boccalino","Italian"],
  ["charles-h","Charles H.","Fine food and spirits","en/"],
  ["h-bar","H. Bar","Course-style cocktails","en/"],
  ["the-market-kitchen","The Market Kitchen","International buffet"],
  ["yu-yuan","Yu Yuan","Cantonese","ko/"]
];
export function localizedSeoul(feed,html) {
  const body=html.replace(/<!--[\s\S]*?-->|<(script|style)\b[^>]*>[\s\S]*?<\/\1>/gi,"");
  const keys=new Set([...body.matchAll(/<a\s[^>]*?href="https:\/\/www\.tablecheck\.com\/{1,2}ko\/shops\/([a-z0-9-]+)\/reserve"/g)].map(m=>m[1]));
  return seoulShops.flatMap(([slug,name,cuisine,locale=""])=>{
    const id=feed.prefix+slug;
    return keys.has(id)?[{listing:"asia-tablecheck-"+id,origin:feed.origin,
      url:"https://www.tablecheck.com/"+locale+"shops/"+id+"/reserve",
      scope:feed.area+"/1/all/any/1",provider:"tablecheck",name,cuisine}]:[];
  });
}
