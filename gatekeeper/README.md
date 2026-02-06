# Gatekeeper – Base Structure

This directory defines the base structure for the Crownland AI
Regulatory Intake & Eligibility Gatekeeper.

The Gatekeeper is a deterministic, non-decisional execution layer
running inside the undisclosed Crownland AI governance runtime.

## Structure

agent/
Execution and orchestration logic only.
No normative content, no rules, no embeddings.

artifacts/
Normative and reference material consumed by the Gatekeeper.
Artifacts are versioned, replaceable, and audit-relevant.

artifacts/_sources/
Raw source material (laws, policies, program rules, excerpts).
Never executed directly.

artifacts/_compiled/
Compiled, normalized, or indexed artifacts derived from sources.
Consumed by the agent at runtime.

artifacts/_meta/
Manifests, hashes, provenance, and version metadata.

run/
Runtime configurations and invocation manifests.

audit/
Audit-ready outputs, traces, and decision explanations.

docs/
Human-readable documentation and institutional framing.

## Principle

Architecture is not disclosed.
Artifacts are inspectable.
The Gatekeeper executes, but does not decide.
