// Runs inside the user's signed-in Google Maps tab. See docs/integrations/google-maps-favorites.md.
// The page's session values stay in this function: results carry only names, counts and public place facts.
window.tabiMaps = async (job) => {
  const HOME = 'https://www.google.com';
  const ADD_TOKEN = 28;
  const wait = (ms) => new Promise((done) => setTimeout(done, ms));
  const stop = (reason, more) => { throw Object.assign(new Error(reason), { reason, more }); };
  const msg = (field, ...parts) => {
    const body = parts.join('');
    return `!${field}m${body.split('!').length - 1}${body}`;
  };
  const text64 = (text) => btoa(String.fromCharCode(...new TextEncoder().encode(text)))
    .replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  const halves = (feature) => feature.split(':').map((half) => BigInt(half).toString());
  const cid = (half) => BigInt.asUintN(64, BigInt(half)).toString();
  const fold = (text) => String(text || '').normalize('NFKC').trim().toLowerCase();
  const digits = (text) => String(text || '').replace(/\D/g, '').replace(/^81/, '0');

  async function get(path, params) {
    const url = new URL(path, HOME);
    for (const [key, value] of Object.entries(params)) url.searchParams.set(key, value);
    let reply;
    try {
      reply = await fetch(url, { credentials: 'same-origin', cache: 'no-store' });
    } catch {
      return { status: 0 };
    }
    if (reply.status === 429 || new URL(reply.url || url).pathname.startsWith('/sorry')) stop('google_check');
    return { status: reply.status, text: await reply.text() };
  }
  const json = ({ status, text }) => {
    if (status !== 200 || !text.startsWith(")]}'")) return null;
    try { return JSON.parse(text.slice(4)); } catch { return null; }
  };

  // The phone page has no session values, so read the desktop page from this tab.
  async function session() {
    const { text = '' } = await get('/maps', { force: 'tt' });
    const start = text.indexOf('window.APP_OPTIONS=');
    const end = text.indexOf(';window.APP_INITIALIZATION_STATE', start);
    const kei = text.match(/var kEI='([\w-]+)'/);
    if (start < 0 || end < 0 || !kei) stop('page_changed');
    let options;
    try { options = JSON.parse(text.slice(start + 19, end)); } catch { stop('page_changed'); }
    const search = new URL(options[3]?.[0] || '/', HOME).searchParams;
    const tokens = (options[28] || []).map((v) => (/^[\w-]{20,}:\d+$/.test(v) ? v : null));
    if (!tokens.some(Boolean)) stop('signed_out');
    // Google moves the save token between builds. A wrong one is refused and changes nothing.
    const order = [0, -1, 1, -2, 2, -3, 3, -4, 4].map((n) => tokens[ADD_TOKEN + n]).filter(Boolean);
    return {
      tokens: order,
      context: `!1s${kei[1]}!7e81!28e2`,
      kei: kei[1],
      params: { authuser: search.get('authuser') || '0', hl: search.get('hl') || 'en', gl: search.get('gl') || 'jp' },
    };
  }

  async function findList(page) {
    const data = json(await get('/locationhistory/preview/mas', { ...page.params,
      pb: `!2m2!1s${page.kei}!7e81!7m1!1i50!12m1!1i50!15m1!1i50!23m2!1i50!3b1!24m2!1i50!3b1!38m2!1i50!3b1` }));
    if (!Array.isArray(data)) stop('lists_unreadable');
    const lists = (data[29]?.[3] || []).filter((row) => row?.[0]?.[0]).map((row) => ({
      ref: msg(1, `!1s${row[0][0]}!2e${row[0][1]}`,
        ...(row[0][2]?.length ? row[0][2] : [[1]]).map((flag) => msg(3, `!1e${flag[0]}`))),
      id: row[0][0], kind: row[0][1], name: row[4] || '', count: row[12] || 0,
    }));
    let found = lists.filter((one) => fold(one.name) === fold(job.list));
    if (!found.length && job.want_to_go) found = lists.filter((one) => one.kind === 3);
    if (found.length !== 1) {
      stop(found.length ? 'same_name_lists' : 'list_not_found',
        { lists: lists.map(({ name, count }) => ({ name, count })) });
    }
    return found[0];
  }

  async function readList(page, list) {
    const data = json(await get('/maps/preview/entitylist/getlist', { ...page.params,
      pb: `${list.ref}!2e2!3e2!4i5000${msg(6, page.context)}!8i3!16b1` }));
    const record = data?.[0];
    if (record?.[0]?.[0] !== list.id) return null;
    const rows = record[8] || [];
    const ids = rows.map((row) => row?.[1]?.[6]?.[1] ?? row?.[8]?.[1]?.[1]).filter(Boolean).map(cid);
    const count = record[12] ?? rows.length;
    return { name: record[4] || list.name || job.list, count, ids: new Set(ids), whole: rows.length === count };
  }

  async function search(page, query, near) {
    const view = near && `!4m8!1m3!1d2000!2d${near.lng}!3d${near.lat}!3m2!1i1024!2i768!4f13.1!7i10!10b1`;
    const data = json(await get('/search', { tbm: 'map', authuser: page.params.authuser, hl: 'ja', gl: 'jp',
      q: query, ...(view ? { pb: view } : {}) }));
    return (data?.[0]?.[1] || []).map((row) => row?.[14])
      .filter((p) => /^0x0*[1-9a-f][0-9a-f]*:0x[0-9a-f]+$/i.test(p?.[10] || '') && p[11] && p[9]?.[2] != null)
      .map((p) => ({ name: p[11], feature: p[10], lat: p[9][2], lng: p[9][3],
        address: p[39] || p[18] || null, telephone: p[178]?.[0]?.[0] || null }));
  }

  async function check(page, list) {
    const before = await readList(page, list);
    if (!before) stop('list_unreadable');
    const places = [];
    for (const place of job.places) {
      const found = new Map();
      const known = () => [...found.values()].some((one) =>
        (place.telephone ? digits(one.telephone) === digits(place.telephone) : place.lat != null));
      const tries = [[place.name, place.lat == null ? null : place], [place.telephone], [place.query]];
      for (const [query, near] of tries) {
        if (!query || known()) continue;
        for (const one of await search(page, query, near)) found.set(one.feature, one);
        await wait(150);
      }
      places.push({ index: place.index, candidates: [...found.values()].slice(0, 10)
        .map((one) => ({ ...one, in_list: before.ids.has(cid(halves(one.feature)[1])) })) });
    }
    return { list: before.name, count: before.count, places };
  }

  async function add(page, list, place) {
    const [hi, lo] = halves(place.feature);
    const feature = `!1y${hi}!2y${lo}`;
    const at = `!3d${Number(place.lat)}!4d${Number(place.lng)}`;
    const item = msg(2, msg(2, msg(6, at), msg(7, feature)), `!3z${text64(place.name)}`, msg(9, msg(1, '!1e1'), msg(2, feature)));
    let status;
    while (page.tokens.length) {
      const reply = await get('/maps/preview/entitylist/createitem', { ...page.params,
        pb: `${list.ref}${item}${msg(3, page.context)}!4s${page.tokens[0]}` });
      if (json(reply)) {
        page.accepted = true;
        return 'accepted';
      }
      status = reply.status;
      if (page.accepted || status !== 400) break;
      page.tokens.shift();
      await wait(150);
    }
    return status === 0 ? 'network' : `refused_${status || 400}`;
  }

  async function save(page, list) {
    const before = await readList(page, list);
    if (!before) stop('list_unreadable');
    const has = (state, place) => state.ids.has(cid(halves(place.feature)[1]));
    const sent = new Map();
    let halted = null;
    let refused = 0;
    for (const place of job.places) {
      if (has(before, place)) { sent.set(place, 'already'); continue; }
      if (halted) { sent.set(place, halted); continue; }
      try {
        sent.set(place, await add(page, list, place));
      } catch (error) {
        sent.set(place, error.reason || 'network');
        halted = 'not_tried';
      }
      refused = sent.get(place) === 'accepted' ? 0 : refused + 1;
      if (refused > 1 || !page.tokens.length) halted = 'not_tried';
      await wait(100);
    }
    // The list answers a few seconds late. Read it until every accepted place shows.
    let after = null;
    const waiting = () => !after || [...sent].some(([place, state]) => state === 'accepted' && !has(after, place));
    for (let n = 0; n < 8 && waiting(); n += 1) {
      if (n) await wait(2000);
      try { after = await readList(page, list) || after; } catch { break; }
    }
    window.tabiMapsList = list.id;
    return { list: before.name, before: before.count, after: after && after.count, whole: Boolean(after?.whole),
      places: [...sent].map(([place, state]) => ({ index: place.index, name: place.name, sent: state,
        in_list: after ? has(after, place) : null })), left_out: job.left_out || [] };
  }

  let result;
  try {
    if (location.origin !== HOME || !location.pathname.startsWith('/maps')) stop('not_maps');
    if (job.step === 'show') {
      if (!window.tabiMapsList) stop('page_reloaded');
      setTimeout(() => location.assign(`/maps/@/data=!4m3!11m2!2s${window.tabiMapsList}!3e3`), 300);
      result = { step: 'show', opening: true };
    } else {
      const page = await session();
      const list = await findList(page);
      result = { step: job.step, ...(await (job.step === 'save' ? save : check)(page, list)) };
    }
  } catch (error) {
    // Never pass on a browser message: it can quote the request address.
    result = { step: job.step, error: error.reason || 'script_failed', ...error.more };
  }
  window.tabiMapsResult = JSON.stringify(result);
  return window.tabiMapsResult;
};
