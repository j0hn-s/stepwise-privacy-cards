# Position paper revision plan v3 (2026-09-29)

Supersedes the v2 outline (`paper/beyond-scalar-epsilon-outline.docx`, last touched
2026-08-28) on the specific points below, in response to advisor feedback received
2026-09-29. Structural/thesis material from v2 not contradicted here still stands.

## 1. Grounding: what the NeurIPS 2026 Position Paper CFP actually requires

Fetched directly from `neurips.cc/Conferences/2026/CallForPositionPapers` — this is the
authoritative constraint, not a paraphrase:

- **Out of scope, explicitly:** "Novel systems/tools presented as core contributions —
  these belong in other tracks." This is a direct hit on the current v2 framing
  ("the catalogue + card + rule engine as the reusable, executable contribution"). That
  framing has to change — see §4 below.
- **In scope:** papers arguing "what *should* be done," using "reasoning, experiments,
  literature synthesis" as support — not reporting completed work.
- **Mandatory structure:** position stated in bold in the introduction; title states the
  position; 9-page limit; 250-word submission rationale; AI-usage disclosure.
- **"Alternative Views" / "Counterarguments and Objections" section: optional but
  explicitly named and encouraged.** In practice, reviewers treat its absence as a
  weakness — the advisor's feedback and the two example papers we could read both
  confirm this. Treat as required.
- **What separates a strong paper from a weak one:** rigorous argumentation (not just
  urgency), claims grounded in technical research, background pitched for readers
  unfamiliar with the subfield, central claim statable in under three sentences.

## 2. What we could and couldn't verify from the example papers

The advisor listed 7 accepted position papers to study. 5 of the 7 OpenReview links are
blocked by bot-detection from this environment (repeatable — not a one-off fetch
failure); you'll need to download those manually if you want their exact structure. Two
arXiv-hosted ones came through:

- **arXiv:2212.06470** ("Publicizing... models... as 'private' could lead to harm...") —
  the closest structural analogue to our own paper: it takes a critical stance on an
  already-adopted practice (cf. our critique of technique-by-fiat mandates), uses no
  dedicated empirical case study, and closes with **"potential paths forward"** (plural)
  rather than one proposed system.
- **arXiv:2608.23642** ("AI Agents Push Humans Out of the Loop") — structure is
  problem → root cause → mechanism → **multiple** proposed design affordances, explicitly
  framed as "these or similar approaches," not a single built solution.

Both confirm the CFP's own language: plural, exploratory solutions, not one delivered
system. **Action item: get the other 5 PDFs manually (logged into OpenReview) and skim
for how they structure the Alternative Views section specifically** — that's the one
element neither of the two accessible papers' abstracts exposed.

## 3. Case study: drop OXFORDIA, keep S-01 only

Advisor's read: OXFORDIA is unfinished (no PET applied yet) and its limitations aren't
useful supporting evidence for *this* paper. Agreed — **remove OXFORDIA from Paper 1
entirely.** Its unmitigated-leakage numbers (MIA AUC≈1.000, Dinur-Nissim reconstruction to
machine precision) are real and valuable, but they belong in Paper 2 (the empirical
adversarial-methods paper), where reporting a measured result is the point, not a
constraint.

**S-01 (FL+TEE+DP-C, medical imaging) becomes the sole case study**, and it's strong
enough to carry this alone — it's built, it has real numbers, and reused correctly it
supports the position without reading as "look what we built":

- Use it as **evidence for the argument, not as the contribution**. E.g.: "In one
  deployed instance we examined [cite S-01], a system reporting ε=4.0 under a named
  accountant still leaves a coordinator-visibility gap unaddressed by that number, and
  independently fails a basic sector-appropriateness check (SECTOR-001 fires AMBER: no
  TRE layer) — illustrating that a single epsilon value does not characterise composed
  risk." That is citing a measurement, not presenting a system.
- Keep S-02 (TRE+TEE+DP-C) as a **citation-grounded configuration class**, not a case
  study — it's real NHS SDE / ONS SRS precedent, not our own built-and-measured instance,
  so it can't accidentally read as "our tool."

## 4. Reframe the "solution": ours is one sketch among several, not the contribution

This is the most consequential change. Current v2 language ("the catalogue + schema +
rule engine... is the paper's contribution") is exactly what the CFP excludes. Revised
approach for the closing section:

**Lead with the position, not the artefact.** The position is: *residual privacy risk
should be reported as a verifiable, evidence-graded composition, not a scalar.* That's
the whole paper's job to argue. The "how" is future work, and future work for a position
paper means **discussing a few different possible approaches**, briefly, roughly equal
weight, ours included but not privileged:

1. **A schema-based evidence-graded card + rule engine** (what we've begun sketching) —
   presented as an existence proof that such reporting is constructible, explicitly
   caveated as unvalidated/incomplete, one paragraph, not a section.
2. **A composition-certification regime** — independent evaluators certify specific
   *compositions* (not individual primitives), analogous to Common Criteria or FIPS
   140-3 module validation. Institutional, not technical — worth naming as a real
   alternative with different cost/adoption tradeoffs.
3. **Mandated comparative disclosure** — a nutrition-label/model-card analogue, but
   composition-level: a regulator requires the composed picture, not a single number, be
   disclosed for high-risk deployments.
4. **A living, community-maintained composition registry** — versioned, cross-referenced
   to literature, closer to a CVE database than a schema library; crowdsourced rather
   than authored by one group.

Each gets roughly comparable space. Ours is one bullet among four, not the payoff the
paper has been building to.

## 5. Strengthen "why current reporting is insufficient" — concrete material to cite

Advisor wants this argued via empirical data, logic, and/or citation — not asserted. We
already have all three in hand; the job is foregrounding them in prose, not new research:

- **Logic:** a guarantee stated for technique X is calibrated against one threat model
  and one interface. Composing X with Y, Z creates cross-interface interactions X's own
  model never accounted for — the composed threat surface is a strict superset of any
  one component's. A single epsilon (or a single technique's certification) is
  necessarily a partial description, not a system-level one.
- **Empirical (ours, already measured):** S-01's own SECTOR-001 rule fires AMBER despite
  a "deployed, audited ε=4.0" headline number; the coordinator-visibility gap is a named,
  unmitigated residual risk on that same card. A single number would have hidden both.
- **Citations, already in the catalogue's own reference lists — just needs foregrounding:**
  - Boenisch et al., EuroS&P 2023 — the *same* epsilon means a ≈2× different real
    guarantee depending on an undisclosed threat-model assumption (honest-but-curious vs
    malicious server) — i.e. epsilon alone isn't even comparable *to itself* across
    deployments without the assumption stated.
  - Kulynych et al., NeurIPS 2024 — epsilon doesn't map cleanly onto attack success rate
    without further stated assumptions.
  - Steinke, Nasr & Jagielski, NeurIPS 2023 — empirical audit lower bounds routinely
    diverge from design-target epsilon, even for one single technique in isolation.
  - Muralidhar et al. 2025 / DAO 216-26 — two national statistical agencies reaching
    opposite technique decisions with no shared comparative evidentiary basis between
    them — real-world proof the field currently has no way to arbitrate this kind of
    disagreement.

## 6. Generalise the configuration classes beyond FL — with citations already in hand

Advisor confirmed the classification idea (fedavg / fedavg+DP / +TEE / +MPC etc.) but
wants it broadened past FL-centrism, with citations proving each class is a commonly-used
configuration, not an invented taxonomy. **This data already exists in
`privacy-explorer/data/pairings.yaml` and `stacks.yaml` — the job is presenting it as an
argument in the paper, not collecting new evidence:**

| Class | Anchor citation | Confidence (already tagged) |
|---|---|---|
| FL alone | McMahan et al. 2017; NHS FLIP, Ping An | deployment_documented |
| FL + DP (P-01) | Xu et al. 2023 — Gboard | deployment_documented |
| FL + MPC (P-02) | Bonawitz et al. 2017; Ball et al. 2024 | deployment_documented |
| FL + TEE (P-03) | Ping An SGX case study; NVIDIA FLARE | deployment_documented |
| FL + TEE + DP-C (S-01) | our own worked instance | — |
| TEE + DP (P-04) | ONS SRS; GDS 2025 UK-US pilot | deployment_documented |
| TRE + DP (P-07) | ONS Safe Outputs | deployment_documented |
| TRE + SDC (P-09) | ONS SDC policy; DAO 216-26 | deployment_documented |
| SYN + DP (P-08) | NIST DP Synthetic Data Challenge | peer_reviewed |

Presenting this table (or its prose equivalent) *is* the citation-backed commonality
argument the advisor asked for — no new lit review needed, just reuse what's already in
the catalogue with its evidence tier surfaced.

## 7. Alternative Views / Counterarguments — draft starting list (needs your review)

These are a first pass, not finished prose — flag which ones you want kept, cut, or
reworded before drafting:

1. **"Epsilon is already standardised (NIST SP 800-226); this solves the problem."**
   Rebuttal: standardising *how to compute* epsilon doesn't address the composition or
   comparison problem across *different* technique families — SP 800-226 evaluates DP
   claims, not DP-vs-SDC-vs-TRE tradeoffs.
2. **"Rule-based mandates (à la DAO 216-26) are simpler and more auditable for
   non-specialists than a multi-axis evidence-graded profile."** Rebuttal: simplicity by
   fiat forecloses comparison against the alternative it replaced; DAO 216-26 itself is
   evidence of a decision made without a shared comparative basis, not proof the
   simplicity is costless.
3. **"This is just model cards / datasheets relabelled."** Rebuttal: model cards are
   narrative documentation; the position argues for a *checkable, composition-aware*
   evidence grading (what's declared vs. what's measured vs. what's certified), a
   structurally different claim than "document your model."
4. **"Comparing fundamentally different guarantee types (a formal DP bound vs. a
   procedural TRE control) is philosophically incoherent — apples to oranges."** This is
   the sharpest one and needs a real answer, not a deflection: the position is *not*
   that all guarantee types collapse to one comparable score — it's that the *evidence
   status* of each layer (exists/planned/missing; reproducible vs. notarised) is
   comparable even when the guarantees themselves aren't. Comparability of evidence
   grade, not comparability of guarantee semantics.
5. **"A composed, multi-technique profile is harder for a regulator or the public to
   interpret than a single number — this could reduce real-world uptake."** This is a
   genuine, only-partially-answerable concern — acknowledge it directly rather than
   arguing it away; note it as a real design tension for whichever future direction (§4)
   gets pursued, not a solved problem.

## 8. Explicit next steps

- [ ] You (and/or advisor) prune/extend the Alternative Views list in §7 — this is the
      one section that most needs a second pair of eyes before drafting prose.
- [ ] Confirm S-01-only case study decision (§3) — OXFORDIA moves to Paper 2 scope.
- [ ] Draft the reframed closing section per §4 (four roughly-equal candidate
      directions) — replaces the current "contribution" framing in the outline docx.
- [ ] Rewrite the Motivation section using §5's logic/empirical/citation triad explicitly
      (currently gestures at DAO 216-26 alone; needs the Boenisch/Kulynych/Steinke
      citations foregrounded, not just listed).
- [ ] Build the §6 table (or its prose form) into the paper directly from
      `pairings.yaml`/`stacks.yaml` — this is a data-pull, not new writing.
- [ ] Manually retrieve the 5 blocked OpenReview papers if you want their exact
      Alternative-Views structural pattern before drafting §7's prose.
- [ ] Hold on committing paper content for the personalization-adapter direction (Q1/Q2
      from the earlier collaborator email) — advisor is still forming a view; see
      `docs/specifications/PERSONALIZATION_ADAPTER_PROPOSAL.md` (updated 2026-09-29 with
      prior-work grounding) for where that stands.
