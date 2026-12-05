# Code certification: Hydraulic_norsken, blocks 3–5, net energy and feedback loop

Issued 2026-12-05, 09:11, by Claude, at the user's request ("revisa el código en detalle y certifica").

**What this certifies:** exactly the 28 files listed in `fingerprint.txt`, by sha256. The fingerprint list itself
has sha256 `15cfb331156f7a181c7aede5eee63724ff02f4ad62a9f5034066fe4a07081419`. The code was fingerprinted before and
after every run below, and was unchanged. **Any other version of these files is not certified.** Some of them were
changed by another session at 08:52 this morning, while this review was under way; the earlier test runs (08:44)
therefore do not count, and everything below was rerun on the fingerprinted bytes.

**How:** every module was read in full. The physics, statistics and ledger were then checked against references
written independently for this certificate (own quadrature, own ODE, a brute-force lateral search, analytic
information values, an exact optimiser, independent re-hashing). The code under test was never used to produce its
own reference values. The existing suites were rerun as well. Environment: the Mac's Linux shell, Python 3.10.12,
numpy 2.2.6, scipy 1.15.3, pandas, pyarrow, pyswmm 2.2.0, Node 22.23.5.

**Independence:** blocks 3–5 were written by another session, so for them the review is independent. The net-energy
scripts and the feedback loop were written in this session, by the same assistant that certifies them. For those,
the checks are this session's own tests, and they are marked **self-verified**, not independent.

## Status levels

| Level | Meaning |
|---|---|
| **CERTIFIED** | an independent reference written for this certificate agrees within the stated tolerance |
| **VERIFIED** | the project's own test passes on the fingerprinted code; no independent reference |
| **SELF-VERIFIED** | code and tests by the certifying session |
| **DEFECT** | wrong behaviour, demonstrated by a script |
| **LIMITATION** | correct as designed, but a stated property does not hold in a case |
| **NOT VERIFIED** | not checked here |

## Results by component

| Component | Status | Evidence (script, output) |
|---|---|---|
| Section closed forms: area, conveyance, critical and normal depth, depth and velocity bands (`hk/section.py`) | **CERTIFIED** | P1: worst relative error 8e-10 against quadrature; bands within 0.5 mm of a 0.5 mm brute-force grid (60 random sections) |
| Backwater standard step (`hk/backwater.py`) | **CERTIFIED** | P2: within 7e-5 m of an independent non-prismatic ODE, 8 reaches. Also VERIFIED against EPA SWMM (`verify_external.py` 13 of 13) |
| Transmission of a stage rise (tangent-linear) | **CERTIFIED** | P3: within 4.2e-4 of a finite difference of the independent ODE |
| Criteria per draw: depth, velocity, zone (`hk/montecarlo.py evaluate`) | **CERTIFIED** for subcritical flow | P4: 0 disagreements in 123 draws. Each criterion was tested on both outcomes (depth 52/71, velocity 17/106, zone 71/52). 37 of 160 draws with Froude² above 0.8 were outside the reference ODE and are **NOT VERIFIED** |
| Bayesian update: reweighting and posterior sampling | **CERTIFIED** | P5: posterior mean and sd within 1.4e-3 m of the conjugate normal result; effective sample size exact |
| Measurement against a `fixed` or `point` prior | **DEFECT D1** | P6: a depth measured at 9.0 ± 0.2 m against a fixed 6.0 m is ignored without warning (posterior 6.00 m, ESS 1000 of 1000). This matters for Filip's `point` values |
| Observation on `q95_ratio` when the prior gives `Q95_m3s` | **DEFECT D2** | P6: posterior sampling ignores it (mean 0.623), reweighting applies it (0.499; measured 0.500). The two update paths disagree |
| Mutual information, weighted counts, Sobol index, resolve probability (`hk/nextmeas.py`) | **CERTIFIED** | I1–I4: MI within 4.7e-4 bits of 1 − H2(e); integer weights equal duplication exactly; resolve probability exact. The I3 tolerance (2e-3) was set after a first run with a tolerance wrong for a binned estimator; stated in the script |
| SURD decomposition (vendored) | **VERIFIED** | `verify_block4.py` 13 of 13 (SURD reproduces its E01 cases) |
| H716 information block (internal consistency) | **CERTIFIED** | I5: entropy equals H2(p); no gain above the entropy; ranks and documented tie rule hold |
| Campaign plan (`hk/campaign.py`) | **CERTIFIED** constraints; optimality not claimed | I6: budget and one-per-site never violated (300 instances). Against the exact optimum: mean shortfall 5.2 %, worst 54.8 %, optimal in 63 %. The code says "greedy", which is accurate |
| Net-energy ratio clamp (negative step ratio set to 0) | **CERTIFIED** harmless on H716 | P7: 0.0000 of the weighted zone draws affected |
| Node / Python state version (`ledger.mjs`, `hk/contract.py`) | **CERTIFIED** | L1: identical on all 19 site folders |
| Evidence hash chain | **CERTIFIED**, with **LIMITATION L1** | L2: 3 chains intact by independent re-hash. L3: editing, deleting or swapping lines is detected. **LIMITATION:** an edit to the newest line is not detected until the next append. Anchoring the head hash (in `ledger.json` or git) would close this |
| Result changed without evidence | **CERTIFIED** | L4: reported by `check` |
| Blocks 3–5 suites | **VERIFIED** | `verify_block3.py` 27 of 27; `verify_block4.py` 13 of 13; `verify_external.py` 13 of 13; `ledger/test_ledger.mjs` 10 of 10 |
| Feedback loop and competing agents (`ledger/feedback.mjs`, `ledger/agents/`) | **SELF-VERIFIED** | `ledger/test_feedback.mjs` 9 of 9. L6 (independent): the survey changes no file inside any site folder |
| Net-energy literature check (`docs/net_energy/`) | **SELF-VERIFIED** | `verify_tseng_musa.py` 14 of 14, `verify_net_energy_sensitivity.py` 2 of 2, `verify_reach_and_rotor.py` 4 of 4 |
| `run_scenarios.py`, `ingest_site.py`, `plan_campaign.py` command-line wrappers | read, not independently tested | **NOT VERIFIED** beyond what `test_ledger.mjs` exercises |
| EasyPlotter block (`docs/net_energy/easyplotter/`) | **NOT VERIFIED today** | `MamasBrain1` is no longer at `Business/MamasBrain1`; `Desktop/Business/MamasBrain1 2` is empty. Last passing run: 2026-12-04, 4 of 4 |
| Data values behind the agents (Länsstyrelsen levels) | **NOT VERIFIED** | extracted by a fetch tool, not viewed by eye |

## What is not certified

- **No site result is certified.** Every result on disk (H716 and both synthetic sites) is stale, because the model
  code changed at 08:52. Rerun with `node ledger/ledger.mjs run --site <id>` before any number goes on a slide.
- **Near-critical flow.** Draws with Froude² above 0.8 were outside the independent reference.
- **The physical model itself.** These checks show the code does what its equations say. They say nothing about
  whether a 1D model, the priors or the net-energy hypothesis describe the real rivers. No field measurement has
  been compared.

## Conditions to keep the certificate valid

1. Before using it, run `python3 docs/certification/fingerprint.py | diff - docs/certification/fingerprint.txt`. Any
   difference means the code is not the certified code.
2. D1 and D2 should be fixed before Filip's `point` priors and real measurements enter. After a fix, rerun
   `docs/certification/certify_*.py` and refingerprint.

## Files

| File | Content |
|---|---|
| `certify_physics.py` / `.out.txt` | P1–P7 |
| `certify_information.py` / `.out.txt` | I1–I6 |
| `certify_ledger.mjs` / `.out.txt` | L1–L6 |
| `fingerprint.py`, `fingerprint.txt` | the certified bytes |
| `suites/` | outputs of every existing suite run for this certificate, plus the before and after fingerprints |

---

## Addendum: recertification of the final code (Norrsken_MAMA_fork, branch blocks-3-5, commit 3bf1471)

Issued 2026-12-05, 09:59, by Claude. The certificate above covers the 09:11 fingerprint. The final code differs in
`hk/montecarlo.py` and `run_block3.py` (fix of D1 and D2, commit c788246), and does not contain the feedback loop
(`ledger/feedback.mjs`, `ledger/feedback_agents.json`, `ledger/agents/*.py`). This addendum certifies exactly the 24
files in `final_3bf1471/fingerprint_final.txt` (sha256 of that list: `50c8672e7820de40573f3e301f8ed967c17ff49405968073c1a6cf54298630ac`).

How: the branch was exported with `git archive` to a scratch folder (the repository was not changed) and every suite
was rerun there. Outputs are in `final_3bf1471/`.

| Suite | Result |
|---|---|
| certify_physics.py (independent references) | 19 pass, 0 fail. P1–P5 as before. **P6 is now a check, not a finding: D1 and D2 are fixed** (point prior 6 m + measurement 9.0 ± 0.2 m gives posterior mean within 0.001 m of 9.0 and sd within 0.0005 m of 0.2; a q95_ratio observation with a Q95_m3s prior now gives the same mean by posterior sampling as by reweighting, within 0.0001). P7 on H716: 0 clamped draws. |
| certify_information.py (independent references) | 15 pass, 0 fail. I6 note unchanged: the campaign plan is greedy, not optimal. |
| certify_ledger.mjs (independent re-hashing) | 6 pass, 0 fail. All 30 Swedish results are current for today's inputs and code. L3 limitation unchanged (an edit of the newest evidence line is invisible until the next append). L6 not run: no feedback loop in this repository. |
| verify_block3.py / verify_block4.py / ledger/test_ledger.mjs (project's own) | 30/30, 9/9, 10/10 |

Status: blocks 3–5 at commit 3bf1471 **CERTIFIED** for the checks above. D1, D2: **closed**. The feedback loop
(this session's) is **NOT in the final repository** and is not covered by this addendum. As before, certification
means the code computes what it states; it is not a validation of the 1D model against a real river (see
`docs/uq/` for the sensitivity of the classes to the depth assumption and to a model error).
