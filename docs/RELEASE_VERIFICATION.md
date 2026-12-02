# Native release verification

On December 2, 2026, the synthetic walkthrough passed from a clean extraction of the pre-publication candidate using Linux x86_64, glibc 2.43, Python 3.11.13, and Git 2.53.0. A fresh virtual environment installed `relate-db==1.1.0` from the cached PyPI wheel via `pip install -r requirements.txt`. A separate `pip download --no-deps -r requirements.txt` retrieved the wheel for hashing. Its SHA-256 matched the published value `8e4f80a8eb0f6085e53ddd97ad778ee12dfdff620afe8dfd00258f6b5562b612`. [PyPI release files](https://pypi.org/project/relate-db/1.1.0/#files)

## Reproduce

For this run, `git archive` extracted the base commit into an empty directory before environment creation. From a fresh checkout, run the [README walkthrough](../README.md#run-the-synthetic-demo) to install the pinned client and reproduce the suite, demo, revalidation, and separate-process comparisons. The recorded run used the same commands with a fixed output directory for the saved artifacts.

The Git handoff commands also ran from the extracted tree. The reopened Git report matched byte for byte after the source repository moved. Two runs of `PYTHONPATH=src .venv/bin/python -m demo.measure_handoff` emitted byte-identical JSON. `PYTHONPATH=src .venv/bin/python -m proofrelay preview --output "$checkout/preview.html"` generated a separate sample HTML report, where `checkout` was the extraction directory. [Git handoff commands](../README.md#compare-two-local-git-commits)

## Observed results

All 24 tests passed with zero skips, including `test_persist_and_reopen_with_real_relate`. Initial command attempts hit a sandbox loopback error. A test retry with Git absent from `PATH` skipped nine tests. The recorded clean run used RTK with `PATH=/usr/bin:/bin` and `PYTHONPATH=src`. Each `report` command opened the same `.rl` read-only in a new process. The reopened target report matched the demo output before revalidation and the rerun output afterward, with both `cmp` calls exiting 0. [Test log](../demo/release/tests.log)

| Criterion | Baseline | Target before rerun | Verified dependency path | Target after rerun |
| --- | --- | --- | --- | --- |
| `checkout-routes` | Passed | Stale | `checkout` → `router` → `routing.yaml` | Passed |
| `webhook-routes` | Passed | Stale | `webhook` → `router` → `routing.yaml` | Failed |
| `pricing-keeps-tiers` | Passed | Reusable | `pricing` → `catalog.json` | Reusable |

Both stale paths contained two `DEPENDS_ON` edges. Their reported `routing.yaml` digests matched the baseline and target fixture bytes and differed across snapshots. The pricing path contained one `DEPENDS_ON` edge, with identical digests matching `catalog.json`. Only `checkout-route-test` and `webhook-route-test` were selected, and the reopened report showed no checks left to rerun.

The four Git scenarios used 12 target checks for the full suite, 4 for the independent transitive selector, and 3 for ProofRelay. Both selectors tied on counts and coverage in the three scenarios with complete maps. ProofRelay abstained on all three criteria in the incomplete scenario. The counts measure the synthetic fixture. [Experiment and limits](PRODUCT_BRIEF.md#experimento-reproduzível)

## Inspect the saved artifacts

The HTML shows all three stages, the typed paths returned by Relate, and the digest comparisons. The saved store contains the state after revalidation. The frozen reports preserve the earlier target state for comparison. [HTML](../demo/release/index.html) · [Relate store](../demo/release/proofrelay.rl) · [Baseline](../demo/release/baseline.json) · [Target](../demo/release/target.json) · [Revalidated](../demo/release/revalidated.json) · [Handoff metrics](../demo/release/handoff-metrics.json)

From an installed checkout, confirm both preserved comparisons and independently reopen the saved store.

```sh
cmp demo/release/target.json demo/release/reopened-target.json
cmp demo/release/revalidated.json demo/release/reopened-revalidated.json
report="$(mktemp)"
PYTHONPATH=src .venv/bin/python -m proofrelay report \
  --store demo/release/proofrelay.rl --snapshot target > "$report"
cmp demo/release/revalidated.json "$report"
sha256sum demo/release/index.html demo/release/proofrelay.rl demo/release/handoff-metrics.json
```

| Artifact | SHA-256 |
| --- | --- |
| `index.html` | `0e9c5383517c9d30108065bb2d69869ecd581008d382015dcc04070366da57c6` |
| `proofrelay.rl` (49,152 bytes) | `89a79b031d78e7474a5231f4c7dd0cd9ecf90dad02e85a48f8b143438ee05e6f` |
| `handoff-metrics.json` | `0384c69d9a59b2c8602f265321a9b828f457ba62d74d3fa8967a4d25d77aa113` |

The entrant handles license and disclosure review, recording, GitHub publication, and manual Devpost submission. [Entrant checklist](SUBMISSION.md#entrant-steps)
