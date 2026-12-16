# AI evidence · S09

Under this draft workflow, use a browser WebChat chatbot for preparation-stage AI work and keep your material interactions attributable. The published assessment instructions govern the permitted method. Supply small synthetic excerpts, leave out credentials and personal data, and check any output before use.

For a project task, tell WebChat your intention, provide the relevant synthetic input and include one example. For instance, ask for a valid temperature fixture and an invalid fixture based on your schema. Check the field names, types and units yourself. Run both through the documented ingestion path and inspect raw and processed SQL by UUID. Record what you actually observed.

## CLO3 cost-benefit prompt

Run comparable baseline and prototype cases first. Supply the schema from [cost-benefit.schema.yml](template/cost-benefit.schema.yml) with the instruction, context and example below.

- **Instruction.** Draft `evidence/cost-benefit.yml` in the supplied schema using only the evidence provided. Use the same unit and comparable procedure for both runs. Identify measured, simulated and estimated inputs. Calculate the difference as prototype minus baseline. Give a supported annual benefit, net benefit and simple payback only where supported. Use null for unsupported figures and list missing inputs.
- **Context.** Provide the requirement ID S09-R30, intended user/activity, procedure and evidence paths, baseline and prototype values/units, installation and recurring costs with currency and sources, and assumptions and inputs for annual projections.
- **Example.** In a synthetic example the operator identifies the conflicting group command in 60 seconds with the manual lookup and in 40 seconds with the prototype. The difference is -20 seconds. Missing task frequency or labour and deployment costs can prevent a monetary projection. Annual net benefit is annual benefit minus annual operating cost. Simple payback uses installation cost divided by positive annual net benefit.

Review the generated numbers and sources before committing. Use `missing_inputs` for unknown inputs or explain when a result is inapplicable. Record who reviewed the calculation and what they checked.

## Your AI record and reflection

Use [the per-person example](template/ai-use.example.yml) to record each material interaction with its ID, UTC date, issue or task, tool and known model, purpose, short prompt and response excerpts, decision, rationale, output used, verification method, actual verification result and repository references. Report limitations when known. Distinguish a proposed result from your observation and mark any redaction. When collaborating, describe your own decision and verification in your own record. With group use only, declare the reason and use your [reflection](template/individual-reflections.example.yml) to explain your attributable action. Link any AI entries you authored. Be prepared to explain your checks and decisions in the individual viva.
