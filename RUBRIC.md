# IoT final exam rubric · S09

The course rubric awards 70 shared points and 30 individual points.

| Criterion | Excellent | Very Good | Satisfactory | Poor | Fail |
| --- | ---: | ---: | ---: | ---: | ---: |
| Prototype execution and integration (25%) | 21–25 | 18–20 | 15–17 | 13–14 | 0–12 |
| Functional, data and reliability (25%) | 21–25 | 18–20 | 15–17 | 13–14 | 0–12 |
| Quality, security, privacy and cost-effectiveness (20%) | 17–20 | 14–16 | 12–13 | 10–11 | 0–9 |
| Structured technical viva and individual understanding (20%) | 17–20 | 14–16 | 12–13 | 10–11 | 0–9 |
| Groupwork peer review and contribution evidence (10%) | 9–10 | 7–8 | 6 | 5 | 0–4 |

- **Execution and integration.** 25 checks cover submission validity, dependencies, configuration, device startup, generated telemetry, internet path, backend, database, dashboard and end-to-end operation. A package that cannot be unpacked or executed also falls in Fail.
- **Functional, data and reliability.** 25 tests cover valid and invalid telemetry, identifiers and timestamps, raw and processed storage, retrieval, indicators, actuator actions, error handling, repeatability and logs. Missing, blocked or non-repeatable required test execution also falls in Fail.
- **Quality, security, privacy and cost-effectiveness.** 20 checks cover architecture, story traceability, acceptance, cost rationale, validation, applicable access control, safe logs and errors, secret exclusion and PDPA-aware handling. Submitted credentials, unjustified sensitive personal data or unsafe handling also trigger Fail.
- **Individual viva.** 20 fixed checks cover your contribution, code, design, data flow, tests, security and privacy, limitations and improvements. Inability to identify your contribution also triggers Fail.
- **Peer review and contribution.** A peer review average of 80–100, 70–79 or 60–69 with individual contribution evidence qualifies for the first three bands respectively. An average of 50–59 or incomplete individual contribution evidence is Poor. An average below 50, missing peer review or absence of verifiable contribution evidence falls in Fail.

The Course Leader provides the student workflows. Creating or editing GitHub workflows and actions carries zero points. AI records support the relevant IoT criteria and individual evidence. The published IoT assessment governs the marking.

## How your submission is validated

The course team evaluates the exact revision submitted to Canvas. Use the [GitHub Actions guide](GITHUB-ACTIONS.md) to match the ZIP, commit SHA and workflow run before uploading. The procedures below describe the Scenario 09 draft. Follow the published IoT assessment instructions for the exam.

1. **Check the ZIP and its provenance.** The staff workflow checks the Canvas receipt against the authorised deadline and verifies the group and roster, ZIP checksum, directory layout, required files and YAML evidence. It compares the submitted project files with the exact merged Git commit. The course team independently retrieves the GitHub Actions artefact for this comparison.
2. **Run the project independently.** Staff start the submitted project in a clean evaluator environment using the configuration and commands you documented. They repeat the evaluation from a fresh state. Automated comparisons use observed results from the gateway, external MQTT, raw and processed SQL, the dashboard and actuator feedback. Staff also verify the smartphone dashboard, recovery steps and any observations that need manual confirmation. The [scenario](SCENARIO.md) describes the expected behaviours.
3. **Check that the evidence supports the results.** Staff match your [YAML records](STUDENT-GUIDE.md#required-evidence-to-write) to the submitted code, tests and comparable baseline and prototype measurements. They check that role enforcement and privacy claims are observable, and that cost assumptions and calculations trace to the cited sources. A valid YAML file establishes its structure. The underlying observations establish whether the criterion passes.

## How the checks become marks

Each verified execution, functional, quality or viva check earns one point in its category. Staff record the expected result, the observed result and its evidence. A failed, missing or submission-blocked check earns zero. When a staff tool or external service prevents verification, the result stays provisional while staff retry or resolve the issue. If a rubric rule triggers Fail, the score is capped at the top of the Fail band for that category.

The 70 technical points are shared. Each student earns up to 20 points from the fixed viva checks and up to 10 from Canvas peer reviews and verifiable contributions. The course team links contributions to the submitted revision and dated GitHub work, then uses the individual reflection and viva to verify what each student did. AI records support the relevant quality, viva and contribution checks when they show an attributable decision and an observed verification result. The number of AI entries and the work of editing GitHub workflows carry no separate points.
