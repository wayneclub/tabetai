// Bound the actual UTF-8 request stream as well as its declared length.
export async function boundedJSON(request,cap) {
  const size=Number(request.headers.get("Content-Length")??Infinity);
  if(!Number.isSafeInteger(size)||size<1||size>cap||!request.body) return null;
  const out=new Uint8Array(size), reader=request.body.getReader();
  let offset=0;
  try {
    for(;;) {
      const {done,value}=await reader.read();
      if(done) break;
      if(value.byteLength>size-offset) { await reader.cancel(); return null; }
      out.set(value,offset);
      offset+=value.byteLength;
    }
    return offset===size?JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(out)):null;
  } catch { return null; }
  finally { reader.releaseLock(); }
}
