# Resume one weekly reviewer

The **same** weekly coordinator owns this private state. No scheduler, worker launcher, source lookup, author, QA runner or publication action is added. Only `refresh_needed` seals source inputs. Reviewer checkpoints additionally require the original initialized repair journal and **completed passing QA**. If build, capture or QA fails, use the normal early feedback/repair rules instead. No-change creates nothing. Do not initialize a new run to recover an old one.

## Seal the source handoff before generation

Finalize preparation, all approved additional public evidence and author mappings for **every** selected track first. Before running any renderer, with each selected document still matching its raw gate baseline, run once as the checkout owner:

```bash
cd "$S"; umask 077; set -euo pipefail; set -C
python3 -B automation/review_checkpoint.py seal-sources --root "$S" --work "$W" > "$W/source-handoff-receipt.json"
SOURCE_ROOT=$(jq -er 'select(.action == "sources_sealed") | .sourceRoot' "$W/source-handoff-receipt.json")
```

Use `--sources "$SOURCE_ROOT/$VERSION"` for each `refresh_development.py` invocation in WEEKLY.md. Retain the source directory, `source-handoff.json` and its separate `.sha256` witness. The handoff checks the actual preparer’s indexed path/size/hash/URL rows, previous manifest, release/ref/compare receipts, registry observations/bodies and any Released archive/verified-source records offline. The compare receipt must name the exact GitHub API and HTML comparison for both frozen commits and corroborate the target in its commit data, including an empty comparison when the commits are identical. It binds **every** file in each selected source tree, including non-indexed sidecars. First candidate freeze, later candidate freezes, and every resume re-read that inventory; no retrospective baseline from QA-era files. Missing original handoff, drift, or incomplete seal: stop rather than sealing different bytes.

Normally a material repair reuses the same immutable source tree. If it needs **additional same-commit evidence**, first reserve the material repair with the existing journal. While `S` is still the exact rejected candidate, make a **new** full copy of the active source tree at `"$W/sources-repair-$N"` (`N` is the latest actual reservation number); add the new verified public files and append their immutable URL/size/hash rows to the relevant indexes. Never alter earlier trees. Finalize the evidence and have the author prepare any checkout edits separately. Before applying those edits or regenerating, run:

```bash
python3 -B automation/review_checkpoint.py seal-sources --root "$S" --work "$W" --repair "$N" > "$W/source-handoff-receipt-repair-$N.json"
SOURCE_ROOT=$(jq -er 'select(.action == "sources_sealed") | .sourceRoot' "$W/source-handoff-receipt-repair-$N.json")
```

Use that returned source root for regeneration, then obtain fresh QA, captures and independent reviews on the changed candidate. The original source identity, registry observations, prior inventories, budget and rejected reports remain bound. This is not a way to repair a missing original receipt, substitute newer upstream bytes, or retry a material rejection as an interruption.

## Freeze before dispatch

Use the existing unprivileged owner, `umask 077`, private persistent `W` (mode 0700), and its separate absolute checkout `S`. Preserve `W/gate.json`, `W/sources/VERSION/` (entire frozen prepared directories), repair journal, anchor, reservation receipts, QA records/logs and all three capture directories per track in place. Never give workers `W` as their input; give each only the approved public role inputs and its unique output path. Never put credentials, private consultation, or tool environments into receipts. One coordinator, at most two workers **in total**; serialize heavy work. Keep `S` frozen. An incomplete freeze is a blocker.

Record the actual fingerprint and use it literally for the round, not a new fingerprint computed on recovery:

```bash
cd "$S"; umask 077; set -euo pipefail; set -C
C=$(python3 -B automation/review_repair.py --root "$S" --fingerprint | jq -er .candidate)
CP="$W/checkpoint-$C"
ck() { python3 -B "$S/automation/review_checkpoint.py" "$1" --root "$S" --work "$W" --candidate "$C" "${@:2}"; }
```

Prepare `QA_PACKET` as a new immutable JSON under `W`. It is the existing **early** feedback packet, with `candidate: C`, actual `processReviewRequired`, and **only one `qa` pass row per selected track**, referencing its original WEEKLY.md wrapper/typed QA record. Add `captures` copied verbatim from that record's `preview` (`reader`, `visual`, `diagram` index path/SHA per track), and `authorTaskIds` mapping each selected track to its actual independently known author ID. The helper verifies original typed QA and the capture bytes; it does not attest that a QA process ran or a reviewer read anything. Do not project a pass from incomplete evidence. Leave the original package of QA artifacts intact.

```bash
ck freeze --packet "$QA_PACKET" > "$W/freeze-$C.json"
```

This binds the raw gate, original budget state, source identity and all files in the frozen public source snapshot, author IDs, role policies, exact checkout fingerprint, capture chain and QA. It saves a binary Git patch against the gate's exact base (`candidate.patch`, including nonignored new files); it doesn't stage paths in the checkout index. Record `S`, `W`, `C`, the base SHA, and the returned freeze receipt in the private run record. Do not publish these artifacts.

## Record each real outcome

`ROLE` is `factual`, `process` when required, or one of the seven WEEKLY.md reader roles. `VERSION` is one selected track. Save the literal public assignment in `BRIEF` under `W`. Give that reviewer only its permitted subset of the already-bound policy, candidate, source and capture files. **The brief is instructions, not an attachment resolver.** Do not dispatch extra files, URLs, live fetches, recursively referenced inputs or previous reviewers’ reports based on free text. For a necessary additional approved public input, retain its concrete bytes in `W` first. Use an explicit immutable JSON array `ATTACHMENTS` under `W`, one `{ "path": "/absolute/original/W/file", "bytes": <integer length>, "sha256": "<raw SHA-256>" }` per file. Never use a URL, directory, symlink, glob or relative path as an attachment. This does not broaden a role's allowed material. Use prose without locators where possible; literal input paths in the brief must identify bound files, not a second attachment channel. Keep the output path and real task identity separate; only those change on retry. On recovery, recheck those exact bytes and digests. A later receipt named `status`, for example, cannot turn that word in a sealed brief into an attachment. Never reconstruct or edit the brief, manifest or attachment.

For example, to declare one approved additional file and use it with a new private `START_RECEIPT` (omit the manifest and leave `EXTRA_ARGS=()` if there are none):

```bash
EXTRA_ARGS=()
# Only if an extra approved public attachment is needed:
jq -n --arg p "$PUBLIC_FILE" --arg h "$(sha256sum -- "$PUBLIC_FILE" | cut -d' ' -f1)" \
  --argjson n "$(wc -c < "$PUBLIC_FILE")" '[{path:$p,bytes:$n,sha256:$h}]' > "$ATTACHMENTS"
EXTRA_ARGS=(--attachments "$ATTACHMENTS")
```

```bash
ck begin --track "$VERSION" --role "$ROLE" --brief "$BRIEF" "${EXTRA_ARGS[@]}" > "$START_RECEIPT"
REPORT=$(jq -er .reportPath "$START_RECEIPT")
```

Only after `begin` succeeds, dispatch that role with its exact candidate inputs, original deadline and `REPORT` as its **create-only final output**. Keep notes/partial drafts elsewhere. Before any retry independently confirm the previous worker is no longer active and that no material verdict was delivered in its output, even outside the final report. Do not terminate a real reviewer to exercise recovery. On synchronous tools, obtain its actual ID at join; if the same reviewer needs an ID-sealing continuation, retain both real handles and the unbound draft, per the original role protocol. An unbound draft is not a pass. A coordinator may confirm an existing join but never replace the reviewer or rewrite its report.

Preserve the actual safe dispatch/join output (including terminal outcome and actual identity, or a retained safe plain-text/JSON dispatch record from the tool) under `W`. `DISPATCH` is a new coordinator receipt under `W` with the following fields; no hardcoded success, synthetic IDs, report reconstruction, or hashing reserialized JSON:

| Field | From |
|---|---|
| `candidate`, `track`, `role`, `reportPath` | The exact `begin` result. |
| `taskId` | Actual independently authenticated dispatch identity. |
| `evidence` | `{ "path": <absolute original dispatch/join artifact in W>, "sha256": <SHA-256 of raw bytes> }`. |
| `outcome` | `pass` or `feedback` after the coordinator authenticates and checks the actual result; `interrupted` **only** for a confirmed terminal infrastructure interruption, no material verdict and no final report. Missing, busy, unknown, malformed or rejected is not interrupted. |
| `reportSha256` | SHA-256 of the raw original report at join; JSON `null` only for confirmed interruption. |

For a completed result, `ROW` is a separate new file containing the single WEEKLY.md feedback row for that track, role and original candidate: `status: pass|feedback`, `reviewerTaskId` from dispatch (include this for factual/process too), and unchanged projected material/minor findings with stable keys. For a reader `receipt` points directly to `REPORT`. For factual/process it points to the original early wrapper whose `evidence` points to `REPORT`. Authenticate the factual/process verdict and scope independently; a wrapper isn't approval. Keep the private row out of other reviewer contexts.

```bash
ck record --track "$VERSION" --role "$ROLE" --dispatch "$DISPATCH" --row "$ROW"
# OR, exclusively, a confirmed interruption with no final report:
ck record --track "$VERSION" --role "$ROLE" --dispatch "$DISPATCH"
```

The immutable result preserves the dispatch and original report digests plus the **feedback binding** validation status, not publication validation. New report and receipt paths per attempt; no overwrites. Failure to bind the artifacts is a hold, not a new dispatch. If the coordinator alone stopped after dispatch, a `pending` stage must first reconcile the original handle/report; no second worker may be started on that role. If reconciliation or validation cannot finish, stop. A confirmed terminal interruption permits **one** fresh dispatch of that exact role on identical inputs. `begin` returns a new report path; `record` saves the new task ID and leaves the original attempt untouched. Check original remaining time before dispatch, accounting for final validation/cleanup; a fresh task is not a new time or repair budget.

### One format refusal

If the complete readers packet passes feedback binding but the final chain refuses a report, keep the original `FINAL/$ROLE.json` refusal, report, row and join. First verify the refusal is for this reader's own report and is solely representational. If the run's one format correction is still available, continue **the same actual reviewer**, not a new reviewer or `begin` attempt. Give only the safe field-format instruction, that reader's original public inputs and its own report. Never forward another role's report, private status or raw diagnostic. The reviewer writes `report-corrected.json` **once**, beside its original report, using the original `reviewerTaskId`. No new reading, findings or decisions. A captured route can be written as its exact absolute URL in a finding or newcomer journey; the section and journey order must stay identical. A single newcomer path or observation string can be wrapped in its required one-item list. Anything not demonstrably the same content is a hold.

Independently verify the original and continuation handles belong to the same actual reviewer, the complete reports differ only in format, and the original observations, evidence, verdict, findings and candidate still match. Save a separate safe raw continuation join and `CONTINUATION` receipt in W: use the `DISPATCH` fields above with the original `candidate`, `track`, `role` and `taskId`, the **actual distinct continuation handle** as `continuationId`, the new report path and raw SHA-256, and `evidence` binding the new join. Neither an identity string nor a coordinator receipt proves who performed the work.

```bash
ck correct --track "$VERSION" --role "$ROLE" --dispatch "$CONTINUATION" --refusal "$FINAL/$ROLE.json"
```

This verifies the original causal refusal and runs the same validator on the corrected bytes. It seals one create-only correction binding, not another result. On refusal keep all artifacts and stop; do not edit the correction or seek another. On success rerun the **entire** final reader handoff in WEEKLY.md with a fresh `FINAL` directory; the packet and every downstream validator now use the separately bound report. No new deadline, material repair or publication authority.

## Resume and hand back to existing gates

Pass the original `S`, `W`, `C`. Every command reloads the bindings; `status` runs the real `review_repair.py` read-only on the reconstructed packet. Missing/changed source, candidate, capture, policy, reports, dispatch, repair state or invalid artifacts: **do not reuse**. Never rewrite a receipt or substitute an earlier build. Use fresh output filenames below (`set -C`); `STATUS`, `PACKET`, and `ADMISSION` must not exist yet.

```bash
ck status --phase early > "$STATUS"
jq -e '.packet' "$STATUS" > "$PACKET"
# Only when .decision.action == "continue" for this complete exact early packet:
python3 -B automation/review_repair.py --root "$S" --gate "$W/gate.json" \
  --journal "$W/review-repairs.jsonl" --feedback "$PACKET" --admit-early > "$ADMISSION"
jq -e '.action == "continue" and .admitted == true' "$ADMISSION" >/dev/null
```

No readers before factual, QA, conditional process checks and this actual admission. In the admitted phase use `ck status --phase readers > "$NEW_STATUS"`. Inspect `.stages[]` (track, role, attempt, status and original paths/IDs) **as well as** `.decision`. `not_started` is a first dispatch; `pending` is not retryable; `interrupted` can retry only that role once with identical inputs. Do not reinvoke a `pass` or `feedback` reviewer. Preserve all prior evidence; if safe, collect remaining readers' independent feedback on those bytes as usual. Do not let a `collect_feedback` decision undo these per-role rules.

Extract `.packet` to a new private file. A material `feedback` enters the existing combined repair decision/reservation, **not** retry. Changed outputs require fresh review and captures in a new candidate checkpoint under the **same W, original gate and existing budget**. Never reset journal, deadline or role history. If time or budget is exhausted, stop.

For each selected track, use the **Final reader handoff** in WEEKLY.md: read a fresh `status --phase readers`, then take the actual report paths, capture indexes and task IDs from that accepted candidate. Never reconstruct filenames from role, track or attempt. Even when the readers decision is `continue`, run **all** original WEEKLY.md final checks on the final candidate: factual, conditional process, typed QA and each chained `newcomer_review.py validate*` with the actual dispatch IDs and original accepted reports, culminating in `validate-diagram-review`; independently verify semantic evidence. Run the final readers-phase `review_repair.py` decision on the exact checkout. A stage pass or checkpoint status cannot publish; don't run publication validators on a known-blocking candidate.

## If the checkout disappeared

Keep the original `W` mounted in place (QA receipts bind absolute paths and the repair anchor binds its original journal inode). Do **not** copy a different run, relocate or recreate the journal, rewrite embedded paths, rediscover a tag, advance to a new upstream head, or regenerate candidate bytes. Restore **only** a missing owned `S` at the original absolute path; if that is impossible, stop. Use the public fork or a verified local mirror containing the exact recorded base. As the existing unprivileged owner, using recorded `BASE`, `S`, `W`, `C`:

```bash
set -euo pipefail; umask 077
CP="$W/checkpoint-$C"; test ! -e "$S"; test ! -L "$S"
test "$(sha256sum "$CP/inputs.json" | cut -d' ' -f1)" = "$(<"$CP.receipts/inputs.json")"
jq -e --arg b "$BASE" --arg c "$C" --arg w "$W" --arg s "$S" \
  '.value | .head == $b and .candidate == $c and .work == $w and .root == $s' "$CP/inputs.json" >/dev/null
test "$(sha256sum "$CP/candidate.patch" | cut -d' ' -f1)" = "$(jq -er .value.patchSha256 "$CP/inputs.json")"
git clone --no-checkout --branch docs-automation https://github.com/gcomte/paykit-landing-page.git "$S"
git -C "$S" checkout --detach "$BASE"; test "$(git -C "$S" rev-parse HEAD)" = "$BASE"
if test -s "$CP/candidate.patch"; then
  git -C "$S" apply --check "$CP/candidate.patch"; git -C "$S" apply "$CP/candidate.patch"
fi
cd "$S"; test "$(python3 -B automation/review_repair.py --root "$S" --fingerprint | jq -er .candidate)" = "$C"
python3 -B automation/review_checkpoint.py status --root "$S" --work "$W" --candidate "$C" --phase early
# Once early admission exists: repeat with --phase readers before resuming the interrupted reader.
```

This restores reviewed checkout bytes and reuses the saved captures, not `node_modules`, build products or a live server. If any remaining original gate needs unavailable evidence or new outputs, stop rather than represent a rebuild as the original capture. The seals detect accidental edits, partial writes and missing artifacts, not a coordinator deliberately rewriting the entire private workspace. Regression command (disposable **synthetic** reviewers only): `PYTHONPATH=automation/tests python3 -B -m unittest -v test_review_checkpoint`.
