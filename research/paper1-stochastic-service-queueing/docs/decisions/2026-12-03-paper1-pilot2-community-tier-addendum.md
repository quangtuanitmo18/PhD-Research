# Paper 1, pilot 2: addendum to run table revision 3 — Community Cloud tier and balance rules scaled with the rate — SIGNED

- **Status: SIGNED 2026-12-03** (sign-off at the end), with C0 at 19 h × rate and Sign 4 unchanged. It amends run table revision 3 (`2026-12-02-paper1-pilot2-run-table-draft.md`, signed 2026-12-03) where section b says so; everything else in revision 3 applies.
- **Tier on the day: Secure.** The researcher chose Secure at once on 2026-12-03 ("kiếm cái secured thuê đi"), without the 3-day Community wait of item c; Community had no A100 SXM stock at two reads that day. The tier is recorded as a condition of the measurement (item a).
- **Date:** 2026-12-03.
- **Class:** B. It changes the whole-rental and balance thresholds of revision 3 §7.3 and §7.4, and it adds the cloud tier as a recorded condition of the measurement. It changes no estimator, split, analysis threshold, source digest, run table, stage cap or image.
- **Spec:** reviewer ruling "REVIEWER RULING, 2026-12-03 (tier)", relayed by the researcher. The researcher's words in chat: "sửa ngưỡng thấp xuống tôi nghĩ chọn được community thì nhanh thôi".
- **Scope:** pilot 2 only. Item 5 of the ruling: the main campaign's tier is decided after pilot 2, from its host evidence.

## a. Tier

- Pilot 2 runs on **RunPod Community Cloud**, `NVIDIA A100-SXM4-80GB` × 1, with image 2k unchanged (template `w2dkxotzfs`, image `…@sha256:ff1e9ef0…9528`, release `ea14a2cf…`).
- The following are recorded as **conditions of the measurement**, together with the storage type read at L1-a (revision 3 §1):
  - the tier;
  - the host id (`machineId` from `get-pod`);
  - the data center;
  - the listed rate.
- The scripts record them at C1 in `c1.env`. `P2_TIER` is required by `c0` and `c1` and is never defaulted.
- The create request is otherwise the one of revision 3: `minVcpuCountPerGpu` 20, the template's 200 GB volume disk at `/workspace`, no network volume.
  - Network volumes do not exist on Community Cloud.
  - Revision 3 §7.3 (zero balance terminates a pod without a network volume) applies as written.

## b. Balance and spend rules scaled with the rate

The rate is the one read at C0 for rule 1, and the one recorded at C1 for every other rule.

| Rule (revision 3) | Revision 3 (fixed) | This addendum | At 2.19 USD/h (Secure) | At 1.39 USD/h (Community, read 2026-12-03) |
|---|---|---|---|---|
| §7.3 rule 1: C0 balance | ≥ max(70 USD, 32 h × rate) | ≥ **19 h × rate** | 41.61 | **26.41** |
| §7.3 rule 2, §7.4 rule 12: whole-rental stop on spend | 60 USD spent | **27.4 h × rate** spent | 60.006 | **38.086** |
| §7.3 rule 6, §7.4 rule 12: whole-rental stop on a typed balance | ≤ 10 USD | ≤ **4.6 h × rate** | 10.074 | **6.394** |
| §7.3 rule 5, §7.4 rule 15: Sign 4 balance | ≥ 19 h × rate | unchanged | 41.61 | **26.41** |

**C0 at 19 h × rate (researcher, 2026-12-03).** The researcher then lowered C0 to 19 h × rate in chat ("hạ c0 và sign4 luôn"), so that the Secure balance of 41.80 USD passes C0 at 2.19 USD/h (41.61). C0 now equals the Sign 4 amount, so **the researcher must top up before Sign 4**: after about 7.5 h (about 17 USD at 2.19) the balance is about 25 USD, below 41.61, and Sign 4 refuses (no C9; the stages before collect are paid but give no collect data; nothing is lost, the export path stays). The reviewer's agreement covered 30 h; 19 h is the researcher's decision, reported to the reviewer with this draft. The researcher also asked to lower Sign 4; that is **not** applied (see the open points).

**Earlier: C0 at 30 h, not 32 h.** The first draft had 32 h. On 2026-12-03 the researcher reported in chat that the reviewer agreed to lower it ("reviewer đồng ý hạ ròi"), after Claude Code proposed 30 h: at 1.39 USD/h this is 41.70 USD, which the balance read that day (41.80 USD) meets.
- Consequence: starting from exactly 30 h × rate, the balance stop (≤ 4.6 h × rate left) binds after 25.4 h of spend, before the spend stop at 27.4 h. The central plan is about 18–19 h, so both stops lie well beyond it.

The stage caps of revision 3 §7.2 are unchanged:
- qualify: 19 800 s and ceil(19 800 ÷ 3 600 × rate, 0.1) USD, which is 7.7 USD at 1.39;
- estimate: 21 600 s / 14 USD;
- collect: 56 000 s / 35 USD.

At a lower rate, each time cap binds before its USD cap.

The ETA check is ETA ≤ min(39 200 s, 24.5 USD ÷ rate × 3 600 s). At 1.39 it gives 39 200 s.

The 1.3 × plan check at C8 (32 053 s) is unchanged.

## c. Stock rule

- Before Sign 0 the researcher (or Claude Code, read-only) checks Community A100 SXM stock 2–3 times a day for 3 days.
- If no Community A100 SXM can be created in that time, pilot 2 falls back to **Secure Cloud**, with the same scaled rules. At 2.19 USD/h these give a C0 balance of 41.61 USD.
- The fallback needs no new signature. It is recorded in the rental note, and `P2_TIER=SECURE` is set at C0 and C1.

## d. Host loss

On Community, a host failure or reboot is handled by stop rule 16 (revision 3 §7.4, with its C2 outcome) and by the pre-collect snapshot (§4). Nothing else changes.
- The snapshot covers qualify, estimate and freeze.
- A collect that is running when the host is lost is not covered.

## Read-only check of 2026-12-03 (item 1 of the ruling)

Reads made through the RunPod MCP, 2026-12-03 about 19:00Z; no spend.

| Item | Community | Secure |
|---|---|---|
| Price, A100 SXM 80 GB (`get-gpu-type`, `get-capacity`) | 1.39 USD/h | 2.19 USD/h |
| Stock (`get-gpu-type`, product POD) | **NONE** (CUDA 13.1 and 13.2 hosts listed, none available) | MEDIUM; LOW in EUR-IS-1, US-KS-2, US-MD-1, US-MO-1, US-WA-1; CUDA 13.2 |
| Per-GPU host minimum in the catalog | not returned while there is no stock | 16 vCPU, 117 GB RAM |
| Network volumes | not offered on Community (RunPod documentation) | per data center; none used |
| Placement filters on create (`create-pod` schema) | `minVcpuCountPerGpu`, `minRamPerGpu`, `minCudaVersion` are accepted for either tier | same |
| Volume disk (`mounts.persistent`, host-local) | accepted for GPU pods; the template sets 200 GB at `/workspace` | same |
| Public TCP for SSH | the template exposes `22/tcp`; a Community pod's public IP can change on restart or migration (RunPod documentation) | IP stable |
| RunPod's note | "no longer accepting new hosts for Community Cloud"; existing capacity remains | — |

Whether a Community host meets the signed preflight cannot be read before a pod exists, because the catalog gives no host minimum while there is no stock. The preflight at C5 is the check:
- probe vCPU ≥ 16;
- RAM ≥ 64 GB;
- free disk;
- `/workspace` a separate mount.

A host that fails it stops at C5, at a cost of about 1–2 USD at 1.39. Two placement filters reduce that risk; see the open points.

## Pins (item 2 of the ruling)

- **`src/`, `environment/`, `configs/`:** no tier pin. The only matches for "community" or "secure" are a model repository name (`mlx-community`) and the words "secure transfer" and "secure private registry" in `environment/nvidia/OPERATOR_HANDOFF.md`. Nothing in `src` changes.
- **Run table revision 3 (signed):**
  - §7.3 rules 1, 2, 5 and 6, and §7.4 rules 12 and 15, carry fixed USD values. Section b above replaces them; the signed text is not edited.
  - §7.3 says "A100 SXM data centers have none [network volume]". On Community this holds for every host.
  - §1 L1-a records the storage type; section a adds the tier, the host id and the data center.
- **Signed note `2026-11-20-paper1-v4-rehearsal-mode-note.md` (line 73):** "The A100 SXM 80 GB of the pilot, Secure Cloud". This describes rental 1 and is history; it is not changed.
- **Operator guide (reference text since the second ruling):** lines 34, 37, 84, 219 and 236 name Secure and 70 USD. The script set is the only source of commands on the day, so the guide is not changed.
- **Template `w2dkxotzfs`:**
  - no tier field;
  - `allowedCudaVersions` is empty, so there is no CUDA floor (see the open points);
  - the image is pulled with the account's registry credential `cmwo2l1xq000r9p2rpezodu4d`.
- **Scripts (changed, item 4):**
  - `p2_checks.py`: the constants of b;
  - `p2-mac.sh`: `need_tier`; `c0` and `c1` require `P2_TIER`; `c1.env` carries `P2_TIER` and `P2_HOST_ID`; the printed create request names `cloud ${P2_TIER}`;
  - `c8-main.sh`: the stop message.
  - The C8S snapshot comment "no network volume" still holds.

## Checks of the scripts (item 4)

`p2_checks.py` was run at 2.19 and 1.39 USD/h, each rule just below and at its threshold, plus bad input: 19 cases, all as expected. The log for the 19 h C0 rule is in `docs/evidence/pilot2-tier-c0-19h-checks-2026-12-03/`; earlier runs: 32 h in `docs/evidence/pilot2-tier-addendum-checks-2026-12-03/`, 30 h in `docs/evidence/pilot2-tier-c0-30h-checks-2026-12-03/`.

Cases at 1.39 USD/h:
- C0: 26.40 refused, 26.41 passes;
- Sign 4: 26.40 refused (no C9), 26.41 passes;
- balance stop: 6.39 gives the whole-rental stop, 6.40 passes;
- spend: at 98 639 s it passes, at 98 640 s (27.4 h) it stops.

Cases at 2.19 USD/h: the same edges at 41.61 (C0 and Sign 4), 10.074 and 60.006; today's balance 41.80 passes C0.

Mac driver:
- `c0` without `P2_TIER` is refused;
- `c1` with an unknown tier is refused;
- `c1` with `COMMUNITY` records the tier and the host id.

## Open points for the reviewer

1. **`minRamPerGpu` 64 and `gpu.minCudaVersion` on the create request.** Both are placement filters that the create schema accepts for either tier.
   - `minRamPerGpu` 64 is the preflight's RAM floor.
   - The template has no CUDA floor. On Community, hosts with older drivers are more likely.
   - This draft does not add them, because the ruling lists only the changes above. Adding them would avoid a host that fails preflight or cannot start the image.
2. **The registry credential on a Community host.**
   - RunPod's host agent uses the account's Docker Hub credential to pull the private image. It is not placed in the pod's environment, so item 4's "no secrets on the pod" holds for the container.
   - On Community, the machine is run by a third-party provider.
   - The researcher may want that token to be read-only and limited to this one repository. This is the researcher's choice; no change is made here.
3. **SSH on Community.**
   - The script set needs direct TCP SSH: `rsync` and `scp` do not work through the proxy.
   - If the created pod shows no direct `22/tcp` mapping within about 10 minutes, the action is: terminate at once (a few minutes of billing), then create again or wait. This is not yet written as a rule.
4. **Stock.** At the read, Community had no A100 SXM. Item c governs.
5. **Sign 4 lowered? Not applied.** The researcher asked to lower Sign 4 as well. The tier ruling keeps it ("Sign 4 balance >= 19 h x rate (unchanged)"). It is the rule that keeps collect from running into a zero balance overnight: collect and export need about 10.7–11.6 h at the slow and central plans, and a pod without a network volume is terminated at zero balance, with the collect data on it. Lowering it needs the reviewer.

## Sign-off

| Role | Name | Date | Choice |
|---|---|---|---|
| Reviewer | reviewer ruling "2026-12-03 (tier)"; signature reported by the researcher in chat ("reviewer kí rồi") | 2026-12-03 | Signed |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-03 | Signed in chat ("kí oke mọi thứ rồi"): this addendum, C0 = 19 h × rate, Sign 4 unchanged, Secure on the day |
