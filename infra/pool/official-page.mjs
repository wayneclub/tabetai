// Restrict canonical redirects to the reviewed domain, its www alias and HTTPS.
// Never send credentials or follow a new query string to an external service.
export async function officialPage(origin,request=fetch,timeout=7000) {
  const start=new URL(origin);
  const host=start.hostname.replace(/^www\./,"");
  const options={redirect:"manual",signal:AbortSignal.timeout(timeout)};
  let site=start;
  for(let hop=0;hop<=2;hop++) {
    if(site.protocol!=="https:" || site.port || site.username || site.password ||
       site.search!==start.search || (site.hostname!==host && site.hostname!=="www."+host))
      throw new Error("redirect_denied");
    const response=await request(site.href,options);
    if(![301,302,303,307,308].includes(response.status)) return response;
    await response.body?.cancel();
    const target=response.headers.get("location");
    if(!target) throw new Error("redirect_denied");
    site=new URL(target,site);
  }
  throw new Error("redirect_loop");
}
