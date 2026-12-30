import {officialPage} from "./official-page.mjs";

// Alternate first-party pages, never a proxy. Keep the original listing key.
const alternatives=new Map([
  ["https://www.sushiseki.com/","https://www.sushiseki.com/reservations"],
  ["https://www.fourseasons.com/seoul/dining/","https://www.fourseasons.com/kr/seoul/dining/"]
]);

export async function readPage(origin,request=fetch,limit=1000000) {
  let response=await officialPage(origin,request);
  const alternate=alternatives.get(origin);
  let fallback=false;
  if(response.status===403 && alternate) {
    await response.body?.cancel();
    response=await officialPage(alternate,request);
    fallback=true;
  }
  if(!response.ok || !response.headers.get("content-type")?.includes("text/html")) {
    await response.body?.cancel();
    throw new Error(response.ok?"not_html":"http_"+response.status);
  }
  let html="";
  for await(const chunk of response.body.pipeThrough(new TextDecoderStream())) {
    html+=chunk;
    if(html.length>limit) throw new Error("oversized");
  }
  return {html,fallback};
}
