// Independent aggregate sanity checks, not a cloud load test.
import assert from "node:assert/strict";
import {LIMITS} from "./menu-contract.mjs";
import {benchmark,scopes,snapshotFor} from "./benchmark-menu-contract.mjs";

const fixtureScopes=scopes(),sizes=[25,100,1000];
assert.equal(fixtureScopes.length,16);
assert.equal(new Set(fixtureScopes.map(s=>JSON.stringify(s))).size,16);
assert.deepEqual([...new Set(fixtureScopes.map(s=>s.market))].sort(),["JP","KR","TW","US"]);
assert.deepEqual([...new Set(fixtureScopes.map(s=>s.channel))].sort(),["dine-in","pickup"]);
for(const scope of fixtureScopes) {
  for(const url of [scope.branch,scope.source]) {
    const fixture=new URL(url);
    assert.equal(fixture.protocol,"https:");assert.ok(fixture.hostname.endsWith(".invalid"));
    assert.equal(fixture.search,"");assert.equal(fixture.hash,"");
  }
  for(const size of sizes) {
    const one=snapshotFor(scope,size,1,100),two=snapshotFor(scope,size,2,101);
    assert.deepEqual(one,snapshotFor(scope,size,1,100),"deterministic authored fixture");
    assert.equal(one.items.length,size);
    assert.equal(new Set(one.items.map(x=>x.name_original)).size,size);
    const texts=one.items.filter(x=>x.description_original).map(x=>x.description_original);
    assert.equal(new Set(texts).size,texts.length);
    assert.ok(texts.length>0&&texts.length<size);
    assert.notEqual(one.pages[0].sha256,two.pages[0].sha256);
    assert.deepEqual(one.pages.slice(1),two.pages.slice(1));
    assert.deepEqual(one.items.slice(50),two.items.slice(50));
    assert.deepEqual(one.items.map(x=>x.name_original),two.items.map(x=>x.name_original));
    assert.equal(new Set(one.items.flatMap(x=>x.sources.map(ref=>ref.page_id))).size,one.pages.length);
    assert.ok(one.pages.length<=LIMITS.pages);
  }
}
const report=await benchmark();
assert.equal(report.real_source_inputs,0);assert.equal(report.actual_cloud_operations,0);
assert.deepEqual(report.cohorts.map(x=>x.items_per_snapshot),sizes);
const equalObjectOps=(ops,gets,puts,deletes)=>assert.deepEqual([ops.gets,ops.puts,ops.deletes],[gets,puts,deletes]);
const checkRead=(reading,n,queries,objectGets,bodyPresent)=>{
  assert.equal(reading.requests,n);
  const ops=reading.operations_per_request;
  equalObjectOps(ops,objectGets,0,0);
  assert.equal(ops.get,queries);assert.equal(ops.all,0);assert.equal(ops.iterate,0);
  assert.equal(ops.exec,0);assert.equal(ops.run,0);assert.equal(ops.sqlite_row_changes,0);
  assert.equal(ops.rows_returned,queries);
  assert.equal(reading.snapshot_json_payload_bytes.min>0,bodyPresent);
  if(!bodyPresent)assert.equal(reading.snapshot_json_payload_bytes.max,0);
  const timing=reading.local_ms;
  assert.equal(timing.n,n);assert.ok(timing.min>=0&&timing.min<=timing.p50&&timing.p50<=timing.p95&&timing.p95<=timing.max);
};
for(const c of report.cohorts) {
  assert.equal(c.scopes,16);assert.equal(c.revisions_published,32);
  assert.equal(c.fixture_variation.unique_names.min,c.items_per_snapshot);
  assert.ok(c.fixture_variation.unique_descriptions.min>0);
  assert.ok(c.fixture_variation.unique_descriptions.max<c.items_per_snapshot);
  assert.ok(c.current_object_size.raw.max<=LIMITS.decoded);
  assert.ok(c.current_object_size.gzip_stored.max<=LIMITS.compressed);
  assert.equal(c.current_object_size.raw.n,16);assert.equal(c.current_object_size.gzip_stored.n,16);
  assert.equal(c.body_size_all_publications.raw.n,32);
  for(const state of Object.values(c.retention)) {
    assert.equal(state.count,16);assert.ok(state.raw>state.gzip_stored&&state.gzip_stored>0);
  }
  assert.deepEqual(c.retention.second_revision,c.retention.after_one_revocation);
  assert.deepEqual(c.retention.after_higher_grant_replacement,c.retention.after_failed_checks);
  const sqlite=c.sqlite.second_revision;
  assert.ok(sqlite.allocated_bytes>c.sqlite.empty.allocated_bytes);
  assert.ok(sqlite.payload_bytes>c.sqlite.empty.payload_bytes&&sqlite.table_bytes>0&&sqlite.index_bytes>0);
  assert.deepEqual(sqlite.rows,{menu_contract_grants:16,menu_contract_heads:16,menu_contract_leases:0});
  assert.ok(c.local_select_query_plan_details.some(d=>d.includes("SEARCH")&&d.includes("menu_contract_heads")));
  equalObjectOps(c.publication_ops,32,32,16);
  equalObjectOps(c.unchanged_publication_ops,1,0,0);
  equalObjectOps(c.revoke_ops,0,0,0);
  equalObjectOps(c.revoked_scope_higher_grant_gap_ops,0,0,0);
  equalObjectOps(c.higher_grant_replacement_ops,1,1,1);
  equalObjectOps(c.source_failure_ops,0,0,0);
  equalObjectOps(c.partial_publication_ops,0,0,0);
  checkRead(c.reads.fresh,32,4,1,true);
  checkRead(c.reads.conditional,32,4,1,false);
  checkRead(c.reads.denied,32,1,0,false);
  checkRead(c.reads.after_source_failure,1,2,0,false);
  checkRead(c.reads.after_partial_publication,1,2,0,false);
  assert.ok(c.reads.conditional.local_envelope_json_bytes.max<c.reads.fresh.local_envelope_json_bytes.min);
  for(const [count,projected] of Object.entries(c.linear_scope_projection)) {
    assert.equal(projected.retained_objects,Number(count));
    assert.equal(projected.object_stored_gzip_decimal_gb,c.retention.second_revision.gzip_stored*Number(count)/16/1e9);
    assert.equal(projected.sqlite_payload_delta_decimal_gb,(sqlite.payload_bytes-c.sqlite.empty.payload_bytes)*Number(count)/16/1e9);
    assert.equal(projected.sqlite_allocated_delta_decimal_gb,(sqlite.allocated_bytes-c.sqlite.empty.allocated_bytes)*Number(count)/16/1e9);
  }
}
console.log("PASS: offline synthetic capacity and operation checks (25/100/1000 items, 16 scopes each)");
