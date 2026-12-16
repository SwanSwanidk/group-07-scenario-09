# GitHub Actions · S09

The Course Leader supplies these workflows in the Lesson 11-derived starter. Your group can adapt them when it changes project paths, commands or interfaces. Workflow implementation carries no IoT rubric points.

## Configure the group repository

- Use the private repository assigned by the course team. Keep both workflow files in `.github/workflows/` at the repository root. The course team enables GitHub Actions and allows the checkout, Python setup, Node setup and artefact upload actions used by the workflows. Both jobs use an Ubuntu runner with Python 3.12 and Node 22. The merge job also needs Docker Compose v2. The supplied YAML declares read-only repository contents access and requires no additional secrets. If the course team protects `main`, the PR check to require is the `check` job in **Check project**.

- Complete [`group.yml`](group.yml) using its [schema](template/group.schema.yml) and [example](template/group.example.yml). Replace the sample group ID and roster, preserve `scenario_id: S09` and quote student IDs. Keep the configured source, test, schema, fixture and dependency paths relative to the repository root. Enter commands as argument arrays. Keep the API and dashboard URLs, MQTT topic, service names and probe fixture aligned with [`compose.yaml`](compose.yaml).

- Commit the authored YAML described in the [student guide](STUDENT-GUIDE.md#required-evidence-to-write) and all supporting files it references. [`requirements-ci.txt`](requirements-ci.txt) supplies the validation tools. The project dependencies are installed from the files listed in `group.yml`.

## CI on the pull request

1. Open a PR targeting `main`. [**Check project**](.github/workflows/check-project.yml) runs when the PR is opened, reopened or updated. It installs the CI tools and declared project dependencies.

2. [`tools/validate.py`](tools/validate.py) checks the synthetic examples against their schemas. [`tools/project.py check`](tools/project.py) validates the authored YAML and referenced files, compiles the configured Python paths and runs the configured Python and frontend test commands when present. Use the PR’s **Checks** tab to find a failure, read its log and push the fix to the same branch.

3. Ask a teammate to review the PR and resolve comments and failed checks before merging. These checks confirm the submission inputs and test results. The course team assesses the evidence against the IoT rubric after submission.

Run the same PR checks locally from the repository root with Python 3.12, Node 22 and Git.

```sh
python -m pip install -r requirements-ci.txt
python tools/project.py install
python tools/validate.py --examples
python tools/project.py check
```

## CI after the merge

1. Merge the approved PR into `main`. [**Build submission ZIP**](.github/workflows/build-submission.yml) listens for closed PRs targeting `main` and runs its build job only when the PR was merged. It checks out the full merge SHA.

2. The job installs dependencies and checks the examples, then runs `python tools/project.py runtime`. The script validates the Compose configuration, starts an isolated stack using the local broker, checks service readiness and traces injected and simulated device telemetry through SQL to the dashboard API. It reruns the code checks and removes the temporary stack.

3. The runtime step writes `evidence/run.yml`, `evidence/runtime.yml` and `evidence/tests.yml`. If you change the readiness endpoints, MQTT payload, database or dashboard API, review the corresponding probes in [`tools/project.py`](tools/project.py) and the settings in [`group.yml`](group.yml). The [README](README.md) gives the local startup and inspection commands.

## CD and Canvas submission

1. After the merge checks pass, `python tools/project.py package` checks the required files and packages the committed project and generated evidence. The workflow uploads `submission-<full-sha>` as a downloadable artefact.

2. In **Actions → Build submission ZIP**, open the successful run for the merge SHA you intend to submit. Download `submission-<full-sha>` from **Artifacts** and extract it to obtain `128-354-final-exam-<group-id>.zip`.

3. Match the ZIP SHA-256 to the run summary using `sha256sum <zip-file>` or PowerShell `Get-FileHash <zip-file> -Algorithm SHA256`. Check that the ZIP has one top-level directory matching its basename and that `evidence/run.yml` records the same merge SHA. One group member uploads the inner ZIP to Canvas and checks the submission confirmation. For an authorised resubmission, use the successful run for the updated merge SHA.
