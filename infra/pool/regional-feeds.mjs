// Only group-owned pages, exact branch links and broad public geography.
export const feeds=[
  {slot:5,origin:"https://www.bellinipasta.com.tw/",brand:"BELLINI Pasta Pasta",company:"-Kjs-HcWr46kJ4XVkjtK",food:"Italian"},
  {slot:2,origin:"https://www.mo-mo.com.tw/",brand:"Mo-Mo-Paradise",company:"-KlcGro3QpVV0OQ_gRcI",food:"Shabu-shabu"},
  {slot:3,origin:"https://www.keioplaza.co.jp/restaurant/",area:"JP/shinjuku",prefix:"keioplaza-"},
  {slot:4,origin:"https://jrwest-hotels.jp/granvia-kyoto/restaurant/",area:"JP/kyoto",prefix:"granvia-kyoto-"},
  {slot:1,origin:"https://www.fourseasons.com/seoul/dining/",area:"KR/seoul",prefix:"four-seasons-hotel-seoul-"}
];
const cities={"台北市":"taipei","新北市":"new_taipei","台中市":"taichung","台南市":"tainan",
  "高雄市":"kaohsiung","新竹市":"hsinchu","桃園市":"taoyuan","嘉義市":"chiayi"};

export function locations(feed,html) {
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
  if(company) {
    for(const chunk of html.split('<article class="store-item"').slice(1)) {
      const card=chunk.split("</article>")[0];
      const city=cities[/store-address">([^<]{3})/.exec(card)?.[1].replace("臺","台")];
      const name=/store-name">([^<]{2,50})<\/h4>/.exec(card)?.[1];
      const links=[...card.matchAll(/href="(https:\/\/inline\.app\/booking\/([-\w]+):inline-live-humaxasia\/([-\w]{20}))(?:\?[^"]*)?"/g)];
      if(city && name && links.length===1 && links[0][2]===company)
        add("TW/"+city,"inline",links[0][3],links[0][1],brand+" "+name,feed.food);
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
