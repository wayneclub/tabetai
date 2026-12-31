// Reviewed venue identities. Discover outbound identifiers only on the venue's
// own page. A selector is mandatory when a site lists several branches.
const cities={CA:"toronto",US:"nyc",JP:"ginza",TW:"taipei",KR:"seoul"};
const seeds=[
 ["CA","Contemporary","Actinolite","www.actinoliterestaurant.com","actinolite","resy"],
 ["CA","Thai","PAI Downtown","www.paitoronto.com","pai-toronto-reservations-toronto","opentable"],
 ["CA","Japanese","Minami Toronto","www.minamitoronto.com","minami-restaurant-toronto","opentable"],
 ["CA","Barbecue","The Carbon Bar","www.thecarbonbar.ca","the-carbon-bar-toronto-2","opentable"],
 ["CA","Latin American","Baro","barotoronto.com","baro-reservations-toronto","opentable"],
 ["CA","French","Aloette Spadina","www.aloetterestaurant.com","aloette-toronto","opentable"],
 ["US","Steak","Bowery Meat Company","www.bowerymeatcompany.com","bowery-meat-company","resy"],
 ["US","Steak","Club A Steakhouse","clubasteakhouse.com","club-a-steakhouse"],
 ["US","Steak","Sparks Steak House","sparkssteakhouse.com","sparks-steak-house-new-york"],
 ["US","French","Le Coucou","lecoucou.com","le-coucou"],
 ["US","French","Le Gratin","legratinnyc.com","le-gratin"],
 ["US","French","Café Boulud","www.cafeboulud.com/nyc/","cafe-boulud-at-maison-barnes"],
 ["US","French","Café d’Alsace","www.cafedalsace.com","cafe-dalsace-reservations-new-york"],
 ["US","French","Le Rivage","www.lerivagenyc.com","le-rivage-new-york"],
 ["US","French","Pastis","pastisnyc.com","pastis"],
 ["US","French","Le Parisien","www.leparisiennyc.com","le-parisien-new-york","opentable"],
 ["US","French","Le Bilboquet","lebilboquetny.com","le-bilboquet-ny-llc"],
 ["US","French","La Mercerie","romanandwilliams.com/pages/lamercerie-homepage/","la-mercerie-at-the-guild"],
 ["US","Seafood","The Clam","www.theclamnyc.com","the-clam-new-york"],
 ["US","Seafood","The Boil Waverly","www.theboilny.com","the-boil-waverly-new-york"],
 ["US","Seafood","Cervo’s","www.cervosnyc.com","cervos"],
 ["US","Seafood","Flex Mussels UES","flexmussels.com","flex-mussels-ues"],
 ["US","Pizza","Emily West Village","www.pizzalovesemily.com","emily-west-village-reservations-new-york"],
 ["US","Pizza","Speedy Romeo","www.speedyromeo.com","speedy-romeo-bk"],
 ["US","Pizza","Una Pizza Napoletana","unapizza.com","una-pizza-napoletana"],
 ["US","Pizza","Ops Brooklyn","www.opsbk.com","ops-bk"],
 ["US","Sushi","Sushi Blossoms","www.sushiblossoms.com","sushi-blossoms-new-york"],
 ["JP","French","L’Osier","losier.shiseido.co.jp/reservation/","shiseido-losier"],
 ["JP","French","BEIGE Alain Ducasse Tokyo","beige-tokyo.com","beige-tokyo"],
 ["JP","French","Les Copains de Dominique Bouchet","www.lescopains.jp","les-copains-de-dominique-bouchet"],
 ["JP","French","レカン","lecringinza.co.jp/lecrin/","lecringinza"],
 ["JP","French","ドミニク・ブシェ トーキョー","www.dominique-bouchet.jp","dominique-bouchet"],
 ["JP","French","ブラッスリー ポール・ボキューズ 銀座","www.hiramatsurestaurant.jp/paulbocuse-ginza/","pbgpaulbocuse"],
 ["JP","French","Restaurant Air","www.restaurant-air.com","restaurant-air"],
 ["JP","Italian","IL PINOLO 銀座","www.il-pinolo.com","il-pinologinza"],
 ["JP","Italian","GINZA CASITA","www.casita.jp/ginza/","casita-ginza"],
 ["KR","Korean","주은","www.restaurantjueun.com","jueun_seoul"],
 ["KR","Korean","비채나","www.bicena.com","bicena"],
 ["KR","French","강민철 레스토랑","www.kangminchul.com","KANGMINCHUL"],
 ["KR","French","Buvette Seoul","ilovebuvette.com","buvetteseoul"],
 ["KR","Contemporary","Restaurant Allen","restaurantallen.com/reservation","allen"],
 ["TW","Cantonese","明宮粵菜廳","www.royal-taipei.com.tw","-LkbJcBU7cuLbz4N4GF6"],
 ["TW","Contemporary","Taïrroir","tairroir.com/reservation/","tairroir"]
];
export const independents=seeds.map(([market,cuisine,name,host,key,only])=>({
  origin:new URL("https://"+host).href,market,cuisine,name,key,only
}));

const patterns={
 CA:{resy:/^https:\/\/resy\.com\/cities\/toronto-on\/venues\/([a-z0-9-]+)$/,
     opentable:/^https:\/\/www\.opentable\.(?:ca|com)\/r\/([a-z0-9-]+)$/},
 US:{resy:/^https:\/\/resy\.com\/cities\/(?:ny|new-york-ny\/venues)\/([a-z0-9-]+)$/,
     opentable:/^https:\/\/www\.opentable\.com\/r\/([a-z0-9-]+)$/,
     yelp:/^https:\/\/www\.yelp\.com\/biz\/([a-z0-9-]+)$/},
 KR:{catchtable:/^https:\/\/(?:app\.catchtable\.co\.kr\/ct|www\.catchtable\.net)\/shop\/([\w-]+)$/},
 JP:{tablecheck:/^https:\/\/www\.tablecheck\.com\/(?:ja\/)?shops\/([a-z0-9-]+)\/reserve$/},
 TW:{inline:/^https:\/\/inline\.app\/booking\/[-\w:]+\/([-\w]+)$/}
};

export function discover(site,html) {
  const {origin,market,cuisine,name,key,only}=site;
  const links=new Map();
  const clean=html.replace(/<!--[\s\S]*?-->/g,"");
  let body=html.replace(/<!--[\s\S]*?-->|<(script|style)\b[^>]*>[\s\S]*?<\/\1>/gi,"");
  if(market==="CA") {
    for(const [,target] of clean.matchAll(/"(?:reservation_url|urlTemplate)"\s*:\s*"(https:\/\/www\.opentable\.ca\/r\/[a-z0-9-]+)(?=["?])/g))
      body+=' <a href="'+target+'">';
  }
  for(const [,url] of body.matchAll(/<a(?=\s)[^>]*?\shref\s*=\s*["'](https:\/\/[^"'?#\s<>]+)(?=["'?#])/gi)) {
    for(const [provider,pattern] of Object.entries(patterns[market])) {
      if(only && provider!==only) continue;
      const id=pattern.exec(url)?.[1];
      if(!id || id!==key) continue;
      const listing="ind-"+provider+"-"+id;
      const row={listing,origin,url,name,cuisine,provider,scope:market+"/"+cities[market]+"/1/all/any/1"};
      const previous=links.get(listing);
      if(!previous || url.length<previous.url.length) links.set(listing,row);
    }
  }
  return links.size===1?[...links.values()]:[];
}
