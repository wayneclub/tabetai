// Version both the job name and this list together. The runner may confirm
// these exact identities only. It cannot supply a URL or add any listing.
export const checks={
  mercerie:{origin:"https://romanandwilliams.com/pages/lamercerie-homepage/",
    ids:{"ind-resy-la-mercerie-at-the-guild":"https://resy.com/cities/new-york-ny/venues/la-mercerie-at-the-guild"}},
  tairroir:{origin:"https://tairroir.com/reservation/",
    ids:{"ind-inline-tairroir":"https://inline.app/booking/tairroir/tairroir"}},
  howlin:{origin:"https://howlinrays.com/",
    ids:{howlinla:"https://www.yelp.com/biz/howlin-rays-los-angeles-7"}},
  seki:{origin:"https://www.sushiseki.com/",page:"https://www.sushiseki.com/reservations",
    ids:{"group-resy-23rd":"sushi-seki-23rd","nyc-seki-ues":"sushi-seki-ues"}},
  seoul:{origin:"https://www.fourseasons.com/seoul/dining/",page:"https://www.fourseasons.com/kr/seoul/dining/",
    ids:Object.fromEntries(["akira-back","boccalino","charles-h","h-bar","the-market-kitchen","yu-yuan"]
      .map(slug=>["asia-tablecheck-four-seasons-hotel-seoul-"+slug,"four-seasons-hotel-seoul-"+slug]))}
};
export function matches(key,id,url) {
  if(["mercerie","howlin","tairroir"].includes(key)) return url===id;
  if(key==="seki") return url==="https://resy.com/cities/new-york-ny/venues/"+id;
  const shop=/^https:\/\/www\.tablecheck\.com\/{1,2}(?:(?:ko|en)\/)?shops\/([a-z0-9-]+)\/reserve$/.exec(url);
  return key==="seoul" && shop?.[1]===id;
}

const api="https://api.github.com/repos/wayneclub/tabetai/actions/";
async function github(path,request) {
  const response=await request(api+path,{redirect:"manual",signal:AbortSignal.timeout(5000),
    headers:{"User-Agent":"Tabetai-Pool","Accept":"application/vnd.github+json"}});
  if(!response.ok) throw Error("check_unavailable");
  return response.json();
}

// Read the public result only. No GitHub credentials, webhook, supplied URL,
// workflow artifact or external data is accepted by the database.
async function individualChecks(now,request) {
  const data=await github("workflows/directory-check.yml/runs?branch=main&per_page=1",request);
  const run=data.workflow_runs[0];
  if(!run || run.status!=="completed" || run.head_branch!=="main" ||
     run.path!==".github/workflows/directory-check.yml" ||
     run.head_repository?.full_name!=="wayneclub/tabetai" ||
     !["schedule","workflow_dispatch"].includes(run.event) || !Number.isSafeInteger(run.id)) return {};
  const at=Date.parse(run.created_at)/1000;
  if(!(at<=now && at>now-36*3600)) return {};
  const {jobs}=await github("runs/"+run.id+"/jobs",request);
  const results={};
  for(const [key,site] of Object.entries(checks)) {
    if(jobs.some(j=>j.run_id===run.id && j.name==="verify-v2-"+key && j.conclusion==="success"))
      results[site.origin]={key,at};
  }
  return results;
}

export async function renewChecked(db,origin,proof,attempt=null) {
  if(!proof || checks[proof.key]?.origin!==origin) return 0;
  const {key,at}=proof;
  const {results}=await db.prepare("SELECT listing,url,verified,revision FROM directory WHERE origin=? AND enabled=1")
    .bind(origin).all();
  const ids=checks[key].ids;
  const verified=results.filter(r=>Object.hasOwn(ids,r.listing) && matches(key,ids[r.listing],r.url));
  if(!verified.length) return 0;
  const updates=verified.filter(r=>r.verified<at).map(r=>db.prepare(
    `UPDATE directory SET verified=?1,revision=revision+1 WHERE listing=?2 AND url=?3
      AND origin=?4 AND revision=?5 AND enabled=1 AND verified<?1 AND NOT EXISTS
      (SELECT 1 FROM directory_closure WHERE listing=?2 AND url=?3)
      AND (?6 IS NULL OR EXISTS (SELECT 1 FROM directory_feed WHERE origin=?4 AND attempted=?6))
      AND NOT EXISTS (SELECT 1 FROM directory_health h WHERE h.listing=directory.listing
        AND h.revision=directory.revision AND h.checked>=?1 AND h.missing>0)`).bind(at,r.listing,r.url,origin,r.revision,attempt));
  if(!updates.length) return 0;
  const changed=await db.batch(updates);
  return changed.reduce((n,r)=>n+r.meta.changes,0);
}

// GitHub's public workflow page also publishes the aggregate result. When the
// API is unavailable, require all jobs to have passed. Fail closed on markup
// changes, redirects, other branches, pull requests or an older workflow.
export async function latestChecks(now,request=fetch) {
  try { return await individualChecks(now,request); }
  catch {
    const root="https://github.com/wayneclub/tabetai/actions/";
    const response=await request(root+"workflows/directory-check.yml",{
      redirect:"manual",signal:AbortSignal.timeout(5000),headers:{"User-Agent":"Tabetai-Pool"}
    });
    if(!response.ok || !response.headers.get("content-type")?.includes("text/html")) return {};
    let html="";
    for await(const chunk of response.body.pipeThrough(new TextDecoderStream())) {
      html+=chunk;
      if(html.length>1000000) return {};
    }
    const raw=/<script type="application\/json" data-target="react-app.embeddedData">([^<]+)<\/script>/.exec(html)?.[1];
    const run=raw && JSON.parse(raw)?.payload?.workflowRunsRoute?.workflowRuns?.[0];
    const at=Date.parse(run?.createdAt?.timestamp)/1000;
    if(!(at<=now && at>now-36*3600) || !/^\d+$/.test(run.id) ||
      run.runUrl!==root+"runs/"+run.id || run.workflowFilePath!==".github/workflows/directory-check.yml" ||
      run.name!==run.title || run.branch?.name!=="refs/heads/main" ||
      !["verify-v2-schedule","verify-v2-workflow_dispatch"].includes(run.title) ||
      run.state?.status!=="WORKFLOW_RUN_STATUS_COMPLETED" ||
      run.state?.conclusion!=="WORKFLOW_RUN_CONCLUSION_SUCCESS") return {};
    return Object.fromEntries(Object.entries(checks).map(([key,site])=>[site.origin,{key,at}]));
  }
}
