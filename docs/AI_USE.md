# AI use disclosure

ChatGPT and Codex were used extensively to research contest rules and alternatives, choose and scope the product, design the agent workflow and proof of concept, implement the Python CLI and synthetic demo, review candidate changes, and draft the submission materials. Codex also helped implement the Git handoff experiment and reconcile its measured results and limitations across the release materials.

The work was organized as tasks with acceptance criteria. A coordinator proposed tasks and decisions, builder agents worked in isolated candidate copies, and separate agents reviewed changes and checked verification commands. The runner integrates reviewed changes. The entrant is responsible for checking originality, accuracy, eligibility, and third-party licenses.

The demo uses synthetic fixture data with a declared dependency map. The product queries Relate directly and requires no AI provider key. The bundled preview uses sample reports and labels their provenance. The release evidence records 24 passing tests and a read-only reopening of the generated store in separate processes. The experiment measures check counts and coverage on synthetic inputs. [Native verification](RELEASE_VERIFICATION.md) · [Experiment](PRODUCT_BRIEF.md#experimento-reproduzível) · [Entrant checklist](SUBMISSION.md#release-checklist)

ChatGPT also assembled the captioned walkthrough from screenshots of the actual Git and Relate demonstration.
