// GitHub installation tokens are created per dispatch and never persisted.
const clientId="Iv23liO3E0rpn7hBOmDX";
const installation="199964525";
const encode=value=>btoa(value).replaceAll("+","-").replaceAll("/","_").replace(/=+$/,"");

export async function installationToken(env,send=fetch) {
  const now=Math.floor(Date.now()/1000);
  const header=encode(JSON.stringify({alg:"RS256",typ:"JWT"}));
  const payload=encode(JSON.stringify({iat:now-60,exp:now+300,iss:clientId}));
  const signingInput=header+"."+payload;
  const key=await crypto.subtle.importKey("pkcs8",Uint8Array.from(atob(env.APP_PKCS8),c=>c.charCodeAt(0)),
    {name:"RSASSA-PKCS1-v1_5",hash:"SHA-256"},false,["sign"]);
  const signature=await crypto.subtle.sign("RSASSA-PKCS1-v1_5",key,new TextEncoder().encode(signingInput));
  const jwt=signingInput+"."+encode(String.fromCharCode(...new Uint8Array(signature)));
  const response=await send("https://api.github.com/app/installations/"+installation+"/access_tokens",{
    method:"POST",redirect:"manual",headers:{"User-Agent":"Tabetai-Learn","Authorization":"Bearer "+jwt,
      "Content-Type":"application/json",Accept:"application/vnd.github+json"},
    body:JSON.stringify({repositories:["tabetai"],permissions:{actions:"write"}})
  });
  if(!response.ok) throw new Error("GitHub installation HTTP "+response.status);
  const data=await response.json();
  if(!data.token || data.permissions?.actions!=="write") throw new Error("Missing workflow permission");
  return data.token;
}
