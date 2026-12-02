# ProofRelay

ProofRelay explains which release checks need revalidation after a dependency changes. It links each acceptance criterion to the check, its original run, and the changed input.

[Watch the 53-second walkthrough and inspect the sample report](https://leeunam.github.io/proofrelay-relate/).

## Run the synthetic demo

Use Python 3.9+ and run these commands from the root of a fresh checkout. Installation requires access to PyPI and pins `relate-db==1.1.0` through `requirements.txt`. Use Git 2.29+ to run the full test suite and the Git handoff below. The demo runs locally with synthetic data and needs no model key.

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

Open `index.html` in a browser and follow the three stages.

1. **Before the change.** Three checks passed. The store records their runs and the inputs they verified.
2. **After the change.** Checkout and webhook both reach the changed `routing.yaml` through the shared router. Expand either path to compare the SHA-256 digests. Pricing stays reusable because `catalog.json` is identical.
3. **After revalidation.** Only checkout and webhook run again. Checkout passes with the new route and webhook fails. Their new results stay in the store.

`proofrelay.rl` is the persistent Relate database. The two `report` invocations reopen it read-only in separate processes. Both `cmp` commands should exit with status 0. The captured `target.json` preserves the pre-rerun state. [Native release verification](docs/RELEASE_VERIFICATION.md)

The verified run is preserved in `demo/release/` with the HTML report, the final `.rl` store, JSON reports and the test log. [Open the saved HTML](demo/release/index.html) · [Inspect the saved store](docs/RELEASE_VERIFICATION.md#inspect-the-saved-artifacts)

## Compare two local Git commits

With Git 2.29+ and the Python environment from the demo, create a synthetic checkout with two commits and a new Relate store.

```sh
handoff_dir="$(mktemp -d)"
.venv/bin/python fixtures/proofrelay/create_git_fixture.py "$handoff_dir/service"
PYTHONPATH=src .venv/bin/python -m proofrelay git-handoff \
  --repo "$handoff_dir/service" --source 'HEAD^' --target HEAD \
  --store "$handoff_dir/impact.rl" > "$handoff_dir/impact.json"
PYTHONPATH=src .venv/bin/python -m proofrelay git-handoff \
  --repo "$handoff_dir/service" --source 'HEAD^' --target HEAD --revalidate \
  --store "$handoff_dir/handoff.rl" > "$handoff_dir/handoff.json"
PYTHONPATH=src .venv/bin/python -m proofrelay report --snapshot baseline \
  --store "$handoff_dir/handoff.rl" > "$handoff_dir/baseline.json"
mv "$handoff_dir/service" "$handoff_dir/service-moved"
PYTHONPATH=src .venv/bin/python -m proofrelay report \
  --store "$handoff_dir/handoff.rl" > "$handoff_dir/reopened.json"
cmp "$handoff_dir/handoff.json" "$handoff_dir/reopened.json"
```

The fixed Python suite passes all three checks in `baseline.json`. The only changed input is `routing.yaml`. In `impact.json`, checkout and webhook are stale through the shared router, while pricing stays reusable. With `--revalidate`, only the two stale checks run on the target. Checkout passes and webhook fails. Pricing retains its baseline execution. Each execution includes its result, full commit SHA, and the SHA-256 digests of the manifest, test code, service code, and input. The `cmp` command should exit with status 0 after reopening the store.

Use `--manifest` to select a repository-relative manifest path when it differs from `manifest.json`. Each revision supplies its own manifest and regular files. Artifact paths are relative to the manifest directory. Git reads raw blobs, so staged and unstaged edits, checkout filters, and hooks have no effect. The suite runs only for the reviewed synthetic manifest. The verifier reads committed configuration as data and executes only the bundled Python tests and service. Reports mark coverage indeterminate for unapproved manifests or Git runs without verifier provenance. Rebuild an older handoff with `git-handoff` and a fresh store to recover verified results.

## Measure the handoff

```sh
PYTHONPATH=src .venv/bin/python -m demo.measure_handoff
```

The experiment compares a full-suite rerun, an independent transitive selector using the same declared inputs, and ProofRelay across four synthetic Git targets. For the routing change, the full suite runs three checks and both selectors run two. They tie in execution count and coverage for all three complete maps. With the incomplete map, ProofRelay marks all three results indeterminate. The JSON records check counts alongside coverage, dependency paths, commit SHAs, digests, and run results. [Results and limits](docs/PRODUCT_BRIEF.md#experimento-reproduzível)

## How Relate is used

An embedded Relate instance persists acceptance criteria, checks, components and typed dependencies, runs, and artifact digests observed per snapshot. A parameterized Cypher query follows dependency paths and retrieves the source run and hashes. The application classifies that result against the declared dependency map. Inspect the edges and digests in the HTML or consume the same evidence as JSON.

## Preview and tests

The bundled preview renders sample reports and labels them visibly. It is useful for viewing the interface without installing Relate.

```sh
PYTHONPATH=src python3 -m proofrelay preview --output /tmp/proofrelay-preview.html
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -v
```

Tests that require Relate or Git are skipped when the corresponding dependency is unavailable.

Built for the [Relate by Neo4j Hackathon](https://relate.devpost.com/). See the [product brief](docs/PRODUCT_BRIEF.md) and [AI use](docs/AI_USE.md).

## License

ProofRelay is licensed under [MIT](LICENSE). See [third-party notices](THIRD_PARTY_NOTICES.md).
