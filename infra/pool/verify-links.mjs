import {execFileSync} from "node:child_process";
import {checks,matches} from "./verified-links.mjs";
const key=process.argv[2];
if(!Object.hasOwn(checks,key)) throw Error("Unknown site");
const {origin,page=origin,ids}=checks[key];
const body=execFileSync("curl",["-q","--fail","--silent","--max-time","15","--max-filesize","1000000",
  "--write-out","\n%{response_code}",page],{encoding:"utf8"}).replace(/<!--[\s\S]*?-->|<(script|style)\b[^>]*>[\s\S]*?<\/\1>/gi,"");
if(!body.endsWith("\n200")) throw Error("Invalid response");
const links=[...body.matchAll(/<a(?=\s)[^>]*?\shref\s*=\s*["']([^"'?#]+)(?=["'?#])/gi)].map(m=>m[1]);
if(!Object.values(ids).every(id=>links.some(url=>matches(key,id,url)))) throw Error("Incomplete link set");
console.log("Confirmed",Object.keys(ids).length,"reviewed links");
