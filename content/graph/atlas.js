/* The only payload is a pre-bounded vocabulary sample; no requests or state storage. */
(() => {
  const $ = id => document.getElementById(id);
  const payload = JSON.parse($('graph-data').textContent);
  const names = new Map(payload.nodes), controls = $('graph-controls');
  const picker = $('graph-focus'), svg = $('graph-map'), list = $('graph-list');
  const narrow = matchMedia('(max-width: 600px)');
  const ns = 'http://www.w3.org/2000/svg';
  function element(tag, attributes, parent) {
    const el = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attributes)) el.setAttribute(k, v);
    parent.appendChild(el); return el;
  }
  function draw(initial) {
    const id = picker.value, lim = narrow.matches ? payload.limits.mobile :
      (initial ? payload.limits.initial : payload.limits.desktop);
    const nodes = new Set([id]), edges = [];
    for (const e of payload.edges) {
      const [a,,b] = e;
      if (a !== id && b !== id) continue;
      const size = new Set([...nodes, a, b]).size;
      if (size > lim[0] || edges.length >= lim[1]) continue;
      nodes.add(a); nodes.add(b); edges.push(e);
    }
    const coords = new Map([[id,[220,105]]]), adjacent = [...nodes].filter(n => n !== id);
    adjacent.forEach((n,i) => {
      const angle = 2*Math.PI*i/adjacent.length;
      coords.set(n,[220+164*Math.cos(angle),105+76*Math.sin(angle)]);
    });
    svg.replaceChildren(); list.replaceChildren();
    const marker = element('marker',{id:'arrow',viewBox:'0 0 10 10',refX:9,refY:5,markerWidth:6,markerHeight:6,orient:'auto'},element('defs',{},svg));
    element('path',{d:'M 0 0 L 10 5 L 0 10 z'},marker);
    for (const [a,r,b] of edges) {
      const [[ax,ay],[bx,by]] = [coords.get(a),coords.get(b)], dist=Math.hypot(bx-ax,by-ay);
      const dx=18*(bx-ax)/dist,dy=18*(by-ay)/dist;
      element('line',{x1:ax+dx,y1:ay+dy,x2:bx-dx,y2:by-dy,'marker-end':'url(#arrow)'},svg);
      const li=document.createElement('li'); li.textContent=a+'. '+names.get(a)+' · '+r+' → '+b+'. '+names.get(b); list.appendChild(li);
    }
    for (const [n,[x,y]] of coords) {
      const g=element('g',{'data-node':n},svg);
      element('title',{},g).textContent=names.get(n);
      element('circle',{cx:x,cy:y,r:15},g);
      element('text',{x,y},g).textContent=n;
      // The select is the keyboard and screen-reader equivalent for SVG nodes.
      g.addEventListener('click',()=>{picker.value=n;draw(false);picker.focus();});
    }
    if (!edges.length) {const li=document.createElement('li');li.textContent=payload.empty;list.appendChild(li);}
    $('graph-status').textContent=payload.selected+': '+names.get(id);
    $('graph-visible').textContent=payload.visible+': '+nodes.size+' / '+edges.length;
  }
  picker.addEventListener('change',()=>draw(false));
  $('graph-reset').addEventListener('click',()=>{picker.value=payload.reset;draw(true);});
  narrow.addEventListener('change',()=>draw(picker.value===payload.reset));
  draw(true); controls.hidden=false;
})();
