# Student guide · S09

1. Confirm the group ID and GitHub roster in [group.yml](group.yml) using its [schema](template/group.schema.yml) and [example](template/group.example.yml). Use your assigned private group repository and one GitHub account per person. Commit with a linked email and record co-authors for shared work.

2. Start [the Lesson 11 stack](README.md) and trace one reading into PostgreSQL and the dashboard. Read the [S09 stories and failure cases](SCENARIO.md). Assign issues using story IDs and agree the inputs, expected results and reset procedure before implementation.

3. Work on a branch. Record design choices and trade-offs, keep inputs synthetic and enforce access at the backend. Run comparable baseline/prototype cases for the cost-benefit record. Test the external synthetic MQTT path, recovery and smartphone dashboard. Track which parts each person implemented or verified.

## Required evidence to write

Create the three group records and two individual records per student before opening the submission pull request.

| Required evidence file | Schema | Example | What to record |
| --- | --- | --- | --- |
| `evidence/group-answer.yml` | [group-answer.schema.yml](template/group-answer.schema.yml) | [group-answer.example.yml](template/group-answer.example.yml) | Architecture, story implementation, baseline differences, inspection, responsible data handling and limitations. Link supporting files. |
| `evidence/cost-benefit.yml` | [cost-benefit.schema.yml](template/cost-benefit.schema.yml) | [cost-benefit.example.yml](template/cost-benefit.example.yml) | S09-R30 stopwatch observations in seconds, prototype minus baseline, actual development hours, cost sources, assumptions and supported projections. |
| `evidence/debugging.yml` | [debugging.schema.yml](template/debugging.schema.yml) | [debugging.example.yml](template/debugging.example.yml) | Trigger, observation, diagnosis, rerun result and contributor for each of F-01 to F-04. |
| `evidence/ai-use/<student-id>.yml` | [ai-use.schema.yml](template/ai-use.schema.yml) | [ai-use.example.yml](template/ai-use.example.yml) | One file per student with a quoted ID and a separate entry for each material interaction. Follow the [AI evidence guide](AI-EVIDENCE.md). |
| `evidence/individual-reflections/<student-id>.yml` | [individual-reflections.schema.yml](template/individual-reflections.schema.yml) | [individual-reflections.example.yml](template/individual-reflections.example.yml) | One file per student with a quoted ID and `topic` and `reflection` entries. Link your contribution, AI entries and supporting evidence. Confirm integrity. |

Use the examples as a starting point and replace the synthetic observations with your actual results. The schema defines the required fields and accepted values. Use checkout-relative paths for evidence references and commit the referenced files. Use a fresh UUID for each rerun, except for the two identical deliveries in the duplicate test. Submit evidence as YAML. Keep free-form TXT, Markdown and screenshots out of the evidence folder. Complete peer reviews privately in Canvas and keep viva notes out of the repository and ZIP.

## Workflow-generated evidence

After the PR merges, GitHub Actions creates these files and includes them in the ZIP.

| Generated evidence file | Schema | Example | What it records |
| --- | --- | --- | --- |
| `evidence/run.yml` | [run.schema.yml](template/run.schema.yml) | [run.example.yml](template/run.example.yml) | Group, scenario, exact commit and workflow run. |
| `evidence/runtime.yml` | [runtime.schema.yml](template/runtime.schema.yml) | [runtime.example.yml](template/runtime.example.yml) | Compose startup, services and observed probe results. |
| `evidence/tests.yml` | [tests.schema.yml](template/tests.schema.yml) | [tests.example.yml](template/tests.example.yml) | Compile and test commands, results and exit codes. |

## Submit and prepare for the exam

1. Link a PR to its issue and describe the tests you ran. Ask a teammate to review it and address the comments and CI failures. Follow [GitHub Actions](GITHUB-ACTIONS.md) to download the ZIP from the correct merged commit and submit it to Canvas.

2. Complete your assigned Canvas peer reviews privately under the published instructions. Prepare to demonstrate the submitted prototype in the group demonstration and to explain your own implementation, evidence and decisions in the individual viva. The controlled viva excludes notes and AI unless an authorised written exception applies.

See the [rubric](RUBRIC.md) for the shared and individual marks. The grading team verifies technical outcomes against the submitted revision and independent observations.
