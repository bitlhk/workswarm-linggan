---
name: trace-rsi
description: Diagnose execution failures, generate reusable extension changes, and evaluate both the repair mechanism and user outcome through Swarm.
---

# Optimize an extension package from its trace

## Establish the optimization contract

Identify the package being optimized, its supported inputs, the requested outcome, and the user's quality priorities. A task example supplies evidence about a capability. State the broader capability and the conditions under which the proposed change applies. Keep test identities, answers, output filenames, and source-specific records in the evaluation cases.

## Diagnose before choosing a modification

Call `rsi_read_trace` for the completed request and follow relevant pages. Call `rsi_read_package` for the manifest and relevant source. Distinguish original inputs, intermediate artifacts, tool-visible results, and final deliverables.

Write a short diagnosis with these fields before staging a candidate.

- `observation` identifies the failed step and its trace IDs.
- `expected_contract` states the user-visible behavior and supported scope.
- `cause` states what the evidence demonstrates, with uncertainty attached to hypotheses.
- `failure_layer` selects package behavior, package integration, runtime or environment, or evaluation.
- `remedy` names the component and the mechanism expected to change.
- `preserved_behavior` names a supported path the change must retain.

Compare failed assertions with the actual artifact first. Equivalent presentation can satisfy the business contract even when a literal assertion rejects it. Resolve an evaluation defect in the evaluation layer and record the corrected meaning. A timeout identifies a stopped execution; its cause still needs evidence from the active step, resource limits, partial artifacts, and external results. Choose a package change once the evidence locates the cause there.

## Use the native package authoring contract

Read `rsi_read_package(authoring_reference="fill-package")` and the relevant `manifest-spec`, `skill-spec`, `tool-spec`, or `rail-spec` from Swarm's built-in `plugin-creator`.

| Evidenced cause | Repair direction | Mechanism to observe |
| --- | --- | --- |
| Information or capability reaches the model, but routing or use is wrong | Skill or prompt | Correct selection and use of the existing capability |
| An operation produces an incorrect result | Script or Tool implementation | The original supported entry point returns the corrected result |
| A callable action exists inside the package but the dialogue cannot reach it | Tool registration or its resource resolution | Swarm invokes the installed Tool and returns its result |
| A rule must run at a lifecycle boundary | Rail | The relevant lifecycle event triggers the behavior |
| An assertion rejects an equivalent correct result | Evaluation | The corrected assertion accepts equivalence and still rejects an incorrect result |

Read the existing function or command contract before reusing a script. Implement callable actions through a registered Tool. Resolve read-only package resources from the installed module and resolve task outputs from the workspace or explicit output argument. Keep the existing entry point working. Generate source, invocation instructions, and manifest declarations together. Use the supplied authoring references instead of guessing import paths or registration shapes.

## Freeze checks for the mechanism and user outcome

Before editing, specify a reproduction, an independent input variation using the same capability, and a supported regression or fallback. Derive expected values from evidence independent of the generated report. For limited evidence, report the exact coverage available.

For each case define the original task query, replay inputs, expected final outcome, and observed mechanism. Use `tool_results` for the model-visible result of a changed action and `tools_not_called` for a path that should skip it. Use artifact assertions for generated files. Select `normalization="whitespace_dashes"` explicitly when optional whitespace and equivalent range dashes are valid. Compare the same case under the same budgets; record resource-related reruns and any revised budget separately.

## Stage, replay, and revise

Call `rsi_prepare_candidate` with the request ID, evidence-backed plan, component names, source changes, `evaluation_cases`, and `case_only_literals`. Use `files` for new source, `replace_text` for exact anchored edits, and `from_workspace` for existing drafts. Register generated components through `changes.registrations`. Review source and examples for copied test identities or answers, including inherited examples relevant to the changed behavior.

After preparation, call `rsi_verify_candidate` for each frozen case. Judge the actual entry point and final artifact separately. Inspect each failure's missing observations before generating another patch. Correct a rejected field or integration error at its source. Preserve a working candidate when the remaining defect belongs to the evaluation or environment. Record assertion corrections with their original result and require re-evaluation. A changed business mechanism requires new evidence that the modified path executed.

## Report the scope of the evidence

Report the diagnosis, mechanism, changed files, case results, conversation references, and unresolved limits. A single-case pass supports that case. A complete frozen suite supports the exercised reproduction, variation, and regression paths. State the observed improvement and the remaining uncertainty separately. When the user is optimizing RSI itself, evaluate its diagnosis, component selection, generated package, and verification decisions; task reports serve as observations in that evaluation.
