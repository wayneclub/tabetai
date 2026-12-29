// Reviewed first-party branch directories. Require the group's exact link format.
export const groups=[
  {origin:"https://www.sushiseki.com/",brand:"Sushi Seki",provider:"resy",
   prefix:"https://resy.com/cities/new-york-ny/venues/sushi-seki-",food:"Sushi"},
  {origin:"https://www.sushiofgari.com/",brand:"Sushi of Gari",provider:"opentable",
   prefix:"https://www.opentable.com/sushi-of-gari-",food:"Sushi"}
];

export function branches(group,html) {
  const unique=new Map();
  html=html.replace(/<!--[\s\S]*?-->|<(script|style)\b[^>]*>[\s\S]*?<\/\1>/gi,"");
  let previous=0;
  for(const match of html.matchAll(/<a\b[^>]*?\shref=["'](https:\/\/[^"'?#]+)(?:\?[^"']*)?["'][^>]*>\s*([^<>]{1,60})\s*<\/a>/gi)) {
    const [,url,label]=match;
    if(!url.startsWith(group.prefix)) continue;
    const context=html.slice(previous,match.index).replace(/<[^>]+>/g," ").replace(/\s+/g," ").slice(-600);
    previous=match.index;
    const slug=url.slice(group.prefix.length);
    if(!/^[a-z0-9-]{2,50}$/.test(slug)) continue;
    const resy=group.provider==="resy";
    if(resy && slug==="ues") continue; // Already owned by the editorial manifest.
    if(!resy && (!/New York, NY 10[0-9]{3}/.test(context) || label.trim()!=="Make a Reservation")) continue;
    const branch=resy?label.trim():slug.split("-").map(word=>word.charAt(0).toUpperCase()+word.slice(1)).join(" ");
    if(!/^[A-Za-z0-9 ]{2,50}$/.test(branch)) continue;
    const name=group.brand+" "+branch;
    if(unique.has(url) && unique.get(url).name!==name) throw Error("ambiguous branch");
    unique.set(url,{listing:"group-"+group.provider+"-"+slug,origin:group.origin,url,
      name,cuisine:group.food,provider:group.provider,scope:"US/nyc/1/all/any/1"});
  }
  return [...unique.values()];
}
