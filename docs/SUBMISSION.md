# ProofRelay Devpost draft

**Project name** ProofRelay

**Tagline** Find which passing release checks still hold after a dependency changes.

## Inspiration

A green test can outlive the configuration it verified. When parallel contributors or coding agents hand work to a maintainer, a report from an earlier revision can leave the maintainer guessing which results still support the release. ProofRelay gives the next reviewer a list of checks to rerun and the evidence behind each selection.

## What it does

ProofRelay compares two snapshots against a declared dependency map. In the synthetic demo, three checks pass in the baseline. The target changes only `routing.yaml`. Both checkout and webhook depend on that file through a shared router. Pricing depends on an unchanged catalog, so its prior result is reusable for the declared inputs. The report provides the acceptance criterion, the original test run, the dependency path, and the recorded and current SHA-256 digests. It can rerun just the stale checks and record their new results. A maintainer can inspect the HTML report and an agent can consume the same evidence as JSON.

The routing example runs two checks on the target versus three for a full-suite rerun. In a four-scenario synthetic Git experiment, ProofRelay and an independent transitive selector tied on check count and coverage in all three scenarios with complete maps. With the incomplete map, ProofRelay marked all three results indeterminate. The experiment measures check counts and coverage on the fixture. [Experiment, commands, and limits](PRODUCT_BRIEF.md#experimento-reproduzível) · [Recorded JSON](../demo/release/handoff-metrics.json)

## How it uses Relate

Python embeds Relate with `relate-db==1.1.0`. The application persists criteria, checks, components, artifacts, runs, snapshots, and per-snapshot artifact digests in a single local `.rl` file. A parameterized Cypher query joins a criterion to its check and source run, traverses typed `DEPENDS_ON` relationships, and returns both versions of each relevant digest. The application uses that graph evidence to classify each check and passes the result to the report renderer. The local file can be reopened in read-only mode for inspection. [Relate Python guide](https://relatedb.ai/docs/get-started/python/) · [Cypher paths](https://relatedb.ai/docs/reference/cypher/patterns/)

**Tools, data, and licenses.** Python 3.9+, the Python standard library, and Relate 1.1.0 power the CLI. Git 2.29+ supports the two-commit handoff and the experiment. The project generates a standalone HTML report for a browser. The code and synthetic fixture live in this repository. Relate is distributed under Apache-2.0. The project code is MIT-licensed. The walkthrough uses project-generated captures and synthetic fixture data, with on-screen captions and no audio. [Relate release](https://github.com/relatedb/relate/releases/tag/v1.1.0) · [Relate Python package and license](https://pypi.org/project/relate-db/1.1.0/)

**AI disclosure.** I used ChatGPT and Codex extensively for rules research, product exploration, architecture, implementation, review, and drafting this submission. The demo workflow uses Relate directly and needs no AI provider key. The full development disclosure is recorded with the project. [AI use](AI_USE.md)

## Reproduce the walkthrough

Run from the root of a fresh checkout with Git 2.29+ for the full suite. Installing the pinned client requires access to PyPI. The generated demo and persistent store are `$demo_dir/index.html` and `$demo_dir/proofrelay.rl`.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
export PYTHONPATH=src
demo_dir="$(mktemp -d)"

.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m proofrelay demo --store "$demo_dir/proofrelay.rl" > "$demo_dir/target.json"
.venv/bin/python -m proofrelay report --store "$demo_dir/proofrelay.rl" --snapshot target > "$demo_dir/reopened-target.json"
cmp "$demo_dir/target.json" "$demo_dir/reopened-target.json"
.venv/bin/python -m proofrelay report --store "$demo_dir/proofrelay.rl" --snapshot baseline > "$demo_dir/baseline.json"
.venv/bin/python -m proofrelay rerun --store "$demo_dir/proofrelay.rl" > "$demo_dir/revalidated.json"
.venv/bin/python -m proofrelay report --store "$demo_dir/proofrelay.rl" --snapshot target > "$demo_dir/reopened-revalidated.json"
cmp "$demo_dir/revalidated.json" "$demo_dir/reopened-revalidated.json"
.venv/bin/python -m proofrelay render \
  --baseline "$demo_dir/baseline.json" \
  --target "$demo_dir/target.json" \
  --revalidated "$demo_dir/revalidated.json" \
  --output "$demo_dir/index.html"
printf '%s\n' "$demo_dir/index.html" "$demo_dir/proofrelay.rl"
```

Each `report` command opens the same database read-only in a separate process. Both comparisons should exit with status 0. Open the generated HTML in a browser.

The verified run is saved in `demo/release/`. [HTML report](../demo/release/index.html) · [Verification and store](RELEASE_VERIFICATION.md)

The bundled preview uses the synthetic reports in `demo/preview.json`. To inspect the interface without installing Relate, run `PYTHONPATH=src python3 -m proofrelay preview --output /tmp/proofrelay-preview.html`. [README](../README.md)

## Demo script

| Time | Screen | Narration |
| --- | --- | --- |
| 0:00–0:15 | Baseline report with three passing checks | “You just received a green release report. Which results can you still trust after the inputs change?” |
| 0:15–0:35 | Show `webhook → router → routing.yaml` in the target report and expand its digests | “Relate follows two dependency edges to the changed routing file and links it back to the webhook criterion and its earlier passing run.” |
| 0:35–1:05 | Compare digests for checkout and the pricing control | “The Cypher query retrieves both versions of each digest. Checkout reaches the same changed file through the router. Pricing reaches the catalog, whose digest matches.” |
| 1:05–1:30 | After-revalidation report | “ProofRelay reran two of the three checks, the same count as the independent transitive selector. Checkout passes and webhook fails on the new inputs. Pricing keeps its earlier run.” |
| 1:30–1:50 | Reopen the `.rl` file in a terminal and show the README | “This local Relate file keeps the evidence. A fresh read-only invocation retrieves the new runs, and you can reproduce the walkthrough from the README.” |

## Release checklist

- [x] A clean extraction of the release base passed all 24 tests with `relate-db==1.1.0` and zero skips, including persistence with the real client and the Git handoff. [Test log](../demo/release/tests.log)
- [x] The CLI preview rendered HTML from `demo/preview.json`, labeled as synthetic sample data.
- [x] The native walkthrough generated the HTML report and persistent `.rl` store. Two read-only processes reopened the store before and after revalidation. Both reports matched byte for byte. The artifacts are preserved locally. [Native release verification](RELEASE_VERIFICATION.md)
- [x] The four-scenario handoff experiment reproduced byte-identical JSON and recorded check counts, coverage and limits. [Handoff experiment](PRODUCT_BRIEF.md#experimento-reproduzível)

### Entrant steps

- [ ] Confirm the repository license, third-party dependency disclosures, media rights, and final AI disclosure.
- [ ] Record the 1:50 walkthrough and check anonymous playback. Add the verified demo link to the Devpost entry.
- [ ] Publish the reviewed GitHub repository with topic `relate`. Verify access while signed out, including the bundled store or its generation instructions. Keep the repository available through the winner announcement and add its link to the Devpost entry.
- [ ] The entrant reviews declarations and submits through their Devpost account. Record the submission confirmation. [Official rules](https://relate.devpost.com/rules) · [Event checklist](https://relate.devpost.com/)
