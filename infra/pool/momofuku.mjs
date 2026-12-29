import {refreshPage} from "./feed-refresh.mjs";
// Only the restaurant group's own location cards are eligible. Match both
// the city on the card and the handoff slug. Never fetch the marketplace.
export const origin="https://www.momofuku.com/";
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
