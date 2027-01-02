# Shadow graph: an experiment, not a recommendation score

Question: on the **same host, with the same installed Tabetai skill, checkout,
model, food database and inputs**, does exposing a bounded explanation path
improve the first evidenced answer? The control has the same skill but does not
call paths. Neither arm changes restaurant ranking. A zero-path response is a
valid observation. Do not substitute the host-v2 unassisted control, grade an
example replay as a host capture, or let the candidate inspect the holdout.

## Protocol and stage gates

The versioned machine-readable protocol is
[`graph-ablation-v1.1/protocol.json`](../../evals/food/graph-ablation-v1.1/protocol.json).
Its canonical hash is printed by the CLI. Metric or budget changes require a
new protocol version and independent registration before any captures. v1.1 supersedes the unmeasured v1 draft before any host registration: it
adds observed resource and timing denominators and explicitly excludes critical
failures from exact-dish and verified-availability credit. The old protocol
is retained unchanged for provenance. No
existing frozen workload, rubric or manifest is modified.

1. Use the [host-v2 workload and privacy/rater rules](food-comparator.md).
   Shakedown (12) and pilot (96) are **public development**. Do not relabel
   either as an independently sealed 240-case full run. The full manifest
   and its gold/receipts must be privately, independently prepared. Register
   separate runs. English development prompts do not establish global quality.
2. Freeze a host-v2 registration with verified host, model, versions, source
   policy, settings, checkout and knowledge pins, equal budgets and the
   independent reference packet set. Wrap the **unchanged** registration:
   `{schema:1, scope:"food-graph-ablation-v1.1", protocol_sha256,
   graph_policy_sha256, host_registration:{…}}`. The graph policy hash binds
   the exact evaluator prompt, flag and allowlisted path strategy; pin the
   same policy for both arms and toggle only the treatment. Archive the digest
   returned by `register` independently *before* collection.
3. Follow the randomized, counterbalanced arm order emitted by `plan`. Keep
   fresh isolated sessions and never send private/evaluation information to
   the live graph. No paid APIs, writes, bookings or follow-ups. Both arms
   use the host-v2 candidate capture fields with `skill_enabled:true`.
   The arm is `flat_skill` or `graph_skill` and `registration_sha256` is the
   **outer** graph registration commitment. Each real eligible capture includes
   a private execution trace: capture metadata including the answer-packet digest but excluding the trace’s own digest,
   operator ID, host evidence digest, graph-policy digest, observed treatment flag
   and unchanged rank-impact marker, integer number of
   path invocations and count returning at least one reviewed path.
   Missing/restricted evidence is ineligible, not imputed. Keep source packets,
   trace receipts, keys, references, recordings and signed-in data outside Git.
4. Export neutral answer packets for independent blind review, following the
   same food rubric. Two independent judges, a later adjudicator for conflicts,
   neither coordinator nor operator. No reviewer sees arms or traces. Blinded
   packet text must itself be neutralized by the private coordinator. Software
   checks bindings and role separation; it cannot verify a human's identity.
5. Report planned/captured/judged denominators, initial response end-to-end
   elapsed distribution, safety/unknowns, exact dish and supported claims,
   path yield, and paired gain over complete, matched clusters. A pair must
   satisfy the host timing/region/order contract. Unknown answers, a missing
   trial or an unreviewed result are not wins. CI is undefined for small or
   unbalanced blocks. All-planned worst/best bounds expose missingness. Neither
   the metric schema nor the test fixtures establish real improvement. Cost, input/output tokens and provider
   calls each retain observation counts; unknown is never zero. First-response
   and independently usable-response latencies use separate observed samples. No automatic public claims or promotion.

## Entry points (no remote provider calls)

From the repo root:

```sh
python tools/run_graph_ablation.py plan --split shakedown
python tools/run_graph_ablation.py report --split pilot
python tools/run_graph_ablation.py register --split pilot --registration "$PRIVATE/reg.json" \
  --references "$PRIVATE/ref.jsonl" --reference-dir "$PRIVATE/refs"
```

`blind-packets` and `report` take the same arguments plus
`--registration-sha256`, `--captures`, `--trace-dir`, `--packet-dir`,
`--blind-key-file`; supply `--judgments` to score. `--manifest` points to the
private independently sealed full workload. Do not send private packet exports
to a website. An unmeasured report preserves planned denominators and gives
null quality ratios. See the [local vocabulary preview](food-graph-preview.md)
for what a separate, strictly bounded display is permitted to show.
