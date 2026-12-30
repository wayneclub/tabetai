// Version both the job name and this list together. The runner may confirm
// these exact identities only. It cannot supply a URL or add any listing.
export const checks={
  seki:{origin:"https://www.sushiseki.com/",page:"https://www.sushiseki.com/reservations",
    ids:{"group-resy-23rd":"sushi-seki-23rd","nyc-seki-ues":"sushi-seki-ues"}},
  seoul:{origin:"https://www.fourseasons.com/seoul/dining/",page:"https://www.fourseasons.com/kr/seoul/dining/",
    ids:Object.fromEntries(["akira-back","boccalino","charles-h","h-bar","the-market-kitchen","yu-yuan"]
      .map(slug=>["asia-tablecheck-four-seasons-hotel-seoul-"+slug,"four-seasons-hotel-seoul-"+slug]))}
};
export function matches(key,id,url) {
  if(key==="seki") return url==="https://resy.com/cities/new-york-ny/venues/"+id;
  const shop=/^https:\/\/www\.tablecheck\.com\/{1,2}(?:(?:ko|en)\/)?shops\/([a-z0-9-]+)\/reserve$/.exec(url);
  return key==="seoul" && shop?.[1]===id;
}
