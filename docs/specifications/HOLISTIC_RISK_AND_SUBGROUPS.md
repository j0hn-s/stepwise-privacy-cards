# Holistic risk + subgroup privacy — architecture & card changes (mapping)

A mapping of the changes needed to move from "one worked example" toward the
broader vision: a practitioner describes a system (PET-enabled architecture +
model + data type + justification for use, plus richer network/data/architecture
features) and the framework assesses privacy risk *holistically* — beyond ε, and
broken down by *who* bears the risk. Per the brief, we are **not** completing this
in one iteration; this maps the work and flags what is safe to start now versus
what needs governance and working-group consultation.

## A. What the method already supports (no change needed)

- **Per-record and per-subject empirical risk** (SQ-1a/1d) — the headline beyond ε.
- **Per-stratum risk**: `per_record_mia_pool` already returns `per_class`
  stratification. The non-sensitive BloodMNIST cell-type class is our stand-in for
  a subgroup; the worst-record rate is reported per class, not only as a maximum.
- **Composability + evidence reasoning**: the rule engine (`COMP-*`/`RISKCAL-*`/
  `SOLID-*`) over declared metadata; see the rule catalogue
  (`solid_deploy/.../rule_catalog.py`) — now the single source the dashboard and
  paper §3 both use.

## B. Card / schema changes to START now (safe, non-sensitive)

1. **`risk_calibration.subgroup_breakdown`** — a first-class block holding, per
   subgroup key, the measured worst-record TPR + CI + the stratum definition. We
   already compute `per_class`; this lifts it into the card so a reviewer sees the
   distribution, not just the max. *Stand-in strata only* (e.g. class label) until
   (D) below.
2. **`system_descriptor`** — a declared block capturing what the practitioner is
   building: `architecture` (PET stack already partly in `pet_components`),
   `model` (family, parameter scale), `data_type` + `data_use_justification`
   (free-text lawful-basis / purpose), and coarse `network` assumptions
   (cross-silo? device classes? outage model?). Most of these already exist
   scattered across the card; the change is to consolidate them into one
   declared-input block so the "parameterised procedure" (paper §4) has a single,
   inspectable input surface.
3. **Rule additions** keyed off the above: e.g. a `RISKCAL-005` advisory when a
   `subgroup_breakdown` shows one stratum's rate exceeding the headline by a
   declared factor (surfacing disproportionate exposure), and an `INFO` rule
   echoing the `data_use_justification` so it travels with the card.

## C. Harness / architecture changes to START now

1. **Surface `per_class` into the result record + card** (wire SQ-1a's
   `mia.per_class` into a `subgroup_breakdown` writer). Small, additive.
2. **A "holistic summary" view**: the rule engine already composes a top severity;
   add a structured summary object (the stepwise chain residuals + the empirical
   headline + the worst subgroup + the evidence-class floor) that the dashboard and
   the card share — this is the "holistic, beyond-ε" read, assembled from existing
   pieces rather than a new score.

## D. Needs governance + working-group consultation (map only; do NOT build yet)

- **Real demographic subgroups** (anything approaching special-category data).
  Out of scope to process here; the framework must instead *reference* governed,
  externally-held strata. The Solid construct is the intended mechanism: a
  subject's attributes live in their pod under their control, and a
  subgroup-conditioned risk query is run with consent, with and for the subject —
  never by assembling a central demographic table. This needs an information-
  governance review and the schema refinement noted below before any real use.
- **Richer card features** (detailed architecture/network/data descriptors strong
  enough to drive an assessment) — the brief is explicit that these "will have to
  be refined further through consultation with various working groups." Treat the
  current `system_descriptor` (B2) as a placeholder shape, not a settled schema.
- **A holistic risk *score***: deliberately resisted. The method's value is a
  transparent, auditable *profile* (chain + empirical rates + subgroup breakdown +
  evidence classes), not a single learned number — the same reason the rule engine
  is predicate-based, not regression-based (paper §3).

## E. Open questions for the collaborators / working groups

- What is the minimal `system_descriptor` that is both expressible by a
  practitioner and meaningful to an assessment?
- Which subgroup definitions are admissible without re-identifying individuals,
  and how are they represented + consented in the Solid pod?
- For "does this *analysis* pose higher risk to this group?", what is the unit of
  analysis (model? feature set? attack?) and how is it declared on the card?

*Status: mapping + B/C started in code where safe (see `subgroup_breakdown`
wiring). D/E gated on governance + working-group input. Last updated 2026-06-05.*
