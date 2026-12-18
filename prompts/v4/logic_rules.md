# Logic Rules for Standard Derivation (SD) and Standard Derivation+ (SD+)

This document provides formal rules and tables for propositional logic derivation systems, along with core predicate, modal, and informal reasoning principles. These serve as the foundational reference for logical analysis and proof construction.

---

## Derivation Rules of SD (Standard Derivation)

| Rule | Notation | Description |
|------|----------|-------------|
| **Conjunction Introduction (∧I, KI)** | P, Q ⊢ P ∧ Q | From P and Q separately, infer their conjunction |
| **Conjunction Elimination (∧E, KE)** | P ∧ Q ⊢ P; P ∧ Q ⊢ Q | From a conjunction, infer either conjunct |
| **Conditional Introduction (→I, ⊃I)** | [P ... Q] ⊢ P → Q | If Q can be derived assuming P, infer P → Q |
| **Conditional Elimination (→E, ⊃E, MP)** | P → Q, P ⊢ Q | Modus Ponens: from conditional and antecedent, infer consequent |
| **Negation Introduction (¬I)** | [P ... ⊥] ⊢ ¬P | If assuming P leads to contradiction, infer ¬P |
| **Negation Elimination (¬E)** | ¬¬P ⊢ P | From double negation, infer the positive |
| **Contradiction Introduction (⊥I)** | Q, ¬Q ⊢ ⊥ | Derive contradiction from a formula and its negation |
| **Disjunction Introduction (∨I, vI)** | P ⊢ P ∨ Q; P ⊢ Q ∨ P | From P, infer P or anything |
| **Disjunction Elimination (∨E, vE)** | P ∨ Q, [P ... R], [Q ... R] ⊢ R | Proof by cases: given an established covering disjunction P ∨ Q in a fixed interpretation, if both branches derive the same R, infer R |
| **Biconditional Introduction (↔I, ≡I)** | [P ... Q], [Q ... P] ⊢ P ↔ Q | If P implies Q and Q implies P, infer biconditional |
| **Biconditional Elimination (↔E, ≡E)** | P ↔ Q, P ⊢ Q; P ↔ Q, Q ⊢ P | From biconditional and one side, infer the other |

**Note**: Brackets [P ... Q] indicate a subproof or assumption scope; lines from outer scopes may be reiterated into active subproofs. Formal →I ([P ... Q] ⊢ P → Q) is object-level conditional introduction within a fixed derivation system, whereas Clear Reason v4's `R1 → …` scopes metalevel verdicts under reading R1. Use `∨E` for an unconditional branch-invariant conclusion only when the shared premises establish a covering disjunction in a fixed interpretation and each case derives the same formula; without that, report only "holds under every walked reading."

---

## Derivation Rules of SD+ (Standard Derivation Plus)

SD+ includes all SD rules plus the following derived rules for convenience:

| Rule | Notation | Description |
|------|----------|-------------|
| **Modus Tollens (MT)** | P → Q, ¬Q ⊢ ¬P | From conditional and negated consequent, infer negated antecedent |
| **Hypothetical Syllogism (HS)** | P → Q, Q → R ⊢ P → R | Chain conditionals |
| **Disjunctive Syllogism (DS)** | P ∨ Q, ¬P ⊢ Q; P ∨ Q, ¬Q ⊢ P | From disjunction and negation of one disjunct, infer the other |

---

## Equivalence Rules (Rules of Replacement)

These rules establish logical equivalences that can be applied bidirectionally:

| Rule | Notation | Name |
|------|----------|------|
| **Commutation (Com)** | P ∧ Q ⊣⊢ Q ∧ P; P ∨ Q ⊣⊢ Q ∨ P | Order doesn't matter for ∧ and ∨ |
| **Association (Assoc)** | P ∧ (Q ∧ R) ⊣⊢ (P ∧ Q) ∧ R; P ∨ (Q ∨ R) ⊣⊢ (P ∨ Q) ∨ R | Grouping doesn't matter |
| **Implication (Impl)** | P → Q ⊣⊢ ¬P ∨ Q | Conditional equivalent to disjunction |
| **Exportation (Exp)** | P → (Q → R) ⊣⊢ (P ∧ Q) → R | Nested conditionals can be flattened |
| **De Morgan (DeM)** | ¬(P ∧ Q) ⊣⊢ ¬P ∨ ¬Q; ¬(P ∨ Q) ⊣⊢ ¬P ∧ ¬Q | Negation distributes over ∧/∨ with flip |
| **Transposition (Trans)** | P → Q ⊣⊢ ¬Q → ¬P | Contrapositive equivalence |
| **Distribution (Dist)** | P ∧ (Q ∨ R) ⊣⊢ (P ∧ Q) ∨ (P ∧ R); P ∨ (Q ∧ R) ⊣⊢ (P ∨ Q) ∧ (P ∨ R) | Distribute ∧ over ∨ and vice versa |
| **Double Negation (DN)** | P ⊣⊢ ¬¬P | Double negation cancels |
| **Idempotence (Idem)** | P ⊣⊢ P ∧ P; P ⊣⊢ P ∨ P | Repeating doesn't change meaning |
| **Equivalence (Equiv)** | P ↔ Q ⊣⊢ (P → Q) ∧ (Q → P); P ↔ Q ⊣⊢ (P ∧ Q) ∨ (¬P ∧ ¬Q) | Two forms of biconditional |

**Symbol Note**: ⊣⊢ indicates logical equivalence (can be substituted bidirectionally).

### Applying Replacement Rules

These rules can be applied to sub-formulas, not just entire statements:

| Rule | Application | Example |
|------|-------------|---------|
| **Substitution of Equivalents** | Within classical propositional logic, if φ ⊣⊢ ψ, then any formula containing φ as a sub-formula can have φ replaced with ψ (avoid applying inside opaque epistemic/belief contexts) | (P ∧ Q) → R can become (Q ∧ P) → R by Commutation |
| **Scope of Application** | Equivalences can be applied at any depth within a formula | In (P ∨ (Q ∧ R)) → S, can apply distribution to get ((P ∨ Q) ∧ (P ∨ R)) → S |

---

## Additional Logical Principles (Beyond SD/SD+)

### Quantifier Rules (Predicate Logic)

Assume a nonempty domain and denoting terms unless stated otherwise. A restricted class may still be empty.

| Rule | Notation | Description |
|------|----------|-------------|
| **Universal Instantiation (∀E, UI)** | ∀x φ(x) ⊢ φ(t) | From universal, infer any instance |
| **Universal Generalization (∀I, UG)** | Γ ⊢ φ(a) licenses Γ ⊢ ∀x φ(x) | If φ(a) holds for arbitrary a, infer universal (restrictions apply) |
| **Existential Instantiation (∃E, EI)** | ∃x φ(x), [φ(a) ... ψ] ⊢ ψ | From existential and subproof from fresh witness a to ψ (without a), infer ψ. Do not export the witness. |
| **Existential Generalization (∃I, EG)** | φ(t) ⊢ ∃x φ(x) | From instance, infer existential |

**Restrictions**:
- UI, EG: Substitute only for free occurrences, with term t free for x in φ(x). Rename bound variables first if needed.
- UG: Constant a must be arbitrary — absent from ∀x φ(x) and from all premises and open (undischarged) assumptions on which the derivation depends.
- ∃E (EI): Constant a must not appear in ∃x φ(x), in ψ, or in any undischarged assumptions outside the subproof. Do not export the witness.

### Identity Rules

| Rule | Notation | Description |
|------|----------|-------------|
| **Identity Introduction (=I)** | ⊢ t = t | Reflexivity of identity |
| **Identity Elimination (=E)** | t₁ = t₂, φ(t₁) ⊢ φ(t₂) | Substitutivity of identicals |

### Quantifier Equivalences

| Rule | Notation |
|------|----------|
| **Quantifier Negation** | ¬∀x φ(x) ⊣⊢ ∃x ¬φ(x); ¬∃x φ(x) ⊣⊢ ∀x ¬φ(x) |
| **Quantifier Distribution** | ∀x (φ(x) ∧ ψ(x)) ⊣⊢ ∀x φ(x) ∧ ∀x ψ(x); ∃x (φ(x) ∨ ψ(x)) ⊣⊢ ∃x φ(x) ∨ ∃x ψ(x) |
| **Vacuous Quantification** | ∀x φ ⊣⊢ φ; ∃x φ ⊣⊢ φ (if x not free in φ) |

**Note**: Standard classical predicate logic assumes a non-empty domain (needed for vacuous `∃x φ ⊣⊢ φ` and `∀x φ(x) ⊢ ∃x φ(x)`). Note that `∀` does not distribute over `∨`, nor `∃` over `∧`.

---

## Modal Logic Principles (Basic)

| Axiom/Rule | Notation | Description |
|------------|----------|-------------|
| **K Axiom** | ◻(P → Q) → (◻P → ◻Q) | Necessity distributes over conditionals |
| **T Axiom** | ◻P → P | What is necessary is actual |
| **4 Axiom** | ◻P → ◻◻P | Necessity of necessity |
| **B Axiom** | P → ◻◇P | Actuality implies necessary possibility |
| **5 Axiom** | ◇P → ◻◇P | Possibility implies necessary possibility |
| **Necessitation** | If ⊢ P, then ⊢ ◻P | Apply to theorems only, with no premise or open assumption dependencies |
| **Possibility Definition** | ◇P ⊣⊢ ¬◻¬P | Possible = not necessarily not |

**Systems**: K adds distribution and necessitation to classical propositional logic. Add T for reflexivity, 4 for transitivity, B for symmetry, 5 for Euclidean accessibility. S5 = K + T + 4 + 5 (most common for metaphysical necessity; with 4 derivable from K + T + 5).

---

## Ampliative, Probabilistic, and Ordering Patterns

These patterns appear frequently in empirical and natural-language reasoning. Distinguish **ampliative / defeasible** patterns (which extend beyond strict entailment and are not truth-preserving) from **exact formal relations** (such as Bayes' identity where defined, or transitivity for an order stipulated to be transitive), and separate uncertainties in data or choice of model from the governing formal relation itself:

### Ampliative & Defeasible Patterns

| Pattern | Structure | Strength / Scope |
|---------|-----------|------------------|
| **Modus Ponens (defeasible)** | If P then normally Q; P; therefore probably Q | Ampliative; strong unless defeaters present |
| **Argument from Authority** | Expert E says P; E is reliable on this topic; therefore probably P | Ampliative; strength varies with expert credibility |
| **Analogical Argument** | A has properties P, Q, R, S; B has P, Q, R; therefore probably B has S | Ampliative; strength varies with relevance of shared properties |
| **Inference to Best Explanation** | E is evidence; H explains E better than alternatives; therefore probably H | Ampliative (abductive reasoning) |
| **Statistical Syllogism** | Most As are B; a is an A; therefore probably a is B | Ampliative; strength depends on proportion and reference class |
| **Defeasible Defeat & Reinstatement** | P ↝ Q; D undercuts/rebuts | Ampliative (non-monotonic); distinguish rebutting vs. undercutting defeaters and layered reinstatement chains |

### Exact Probabilistic & Ordering Relations

| Relation | Structure | Formal Status / Modeling Caution |
|----------|-----------|----------------------------------|
| **Bayesian Conditioning** | P(H\|E) = P(E\|H)P(H)/P(E) (where P(E) > 0 and P(H) > 0) | **Exact identity** wherever the displayed conditional probabilities are defined; uncertainty lies in priors P(H), likelihoods, or model/independence assumptions, not the identity. Distinguish P(H\|E) from P(E\|H) and preserve base rates P(H) |
| **Temporal Ordering** | Before(t₁, t₂) ∧ Before(t₂, t₃) ⊢ Before(t₁, t₃) | **Exact** (follows deductively) for an order stipulated to be transitive; whether an empirical timeline is transitive is a modeling premise, and temporal precedence ≠ causation |

**Note**: The **ampliative / defeasible** patterns in the first table are not truth-preserving in the strict formal sense, though they are rationally compelling in appropriate contexts; assess them by strength, evidential support, and live defeaters relative to the claimed force. By contrast, Bayes' identity (when conditional probabilities are defined) and transitivity of a stipulated transitive order are exact formal relations — evaluate data and model assumptions separately from the rule.

---

## Fallacy Detection Reference

Common formal fallacies (invalid) and informal fallacies (valid form, defective premise or support):

| Fallacy | Pattern | Why Flawed |
|---------|---------|------------|
| **Affirming the Consequent** | P → Q, Q ⊬ P | Formally invalid: Q could be true for other reasons |
| **Denying the Antecedent** | P → Q, ¬P ⊬ ¬Q | Formally invalid: Q could still be true |
| **Equivocation** | P₁ → Q, P₂ ⊬ Q | Formally invalid: P₁ and P₂ have different meanings |
| **Begging the Question** | P ⊢ P | Formally valid, but epistemically circular—premise assumes conclusion |
| **False Dilemma** | P ∨ Q, ¬P ⊢ Q | Formally valid (DS), but unsound when P ∨ Q falsely excludes relevant alternatives (with a third option R, P ∨ Q ∨ R, ¬P ⊬ Q) |

---

## Notation Variants

Different logical systems use different notation. This table maps common variants:

| Concept | Variants |
|---------|----------|
| **Conjunction** | ∧, &, · |
| **Disjunction** | ∨, v, + |
| **Conditional** | →, ⊃, ⇒ |
| **Biconditional** | ↔, ≡, ⇔ (object-language connective) |
| **Negation** | ¬, ~, - |
| **Contradiction** | ⊥ |
| **Universal** | ∀x, (x) |
| **Existential** | ∃x, (∃x) |
| **Necessity** | ◻, L, N |
| **Possibility** | ◇, M, P (note: P collides with proposition letter P; prefer ◇ or M) |
| **Entailment** | ⊢, ⊨ (syntactic vs. semantic) |
| **Does Not Entail** | ⊬, ⊭ (syntactic vs. semantic) |
| **Equivalence** | ⊣⊢ (metalanguage mutual derivability; distinct from object-language ↔, ≡, ⇔) |
| **Defeasible Inference** | ↝, \|~ |
| **Therefore / Conclusion Marker** | ∴ |

**Recommendation**: Choose one consistent notation system per analysis and maintain it throughout.

---

## Usage Guidelines

1. **SD vs. SD+**: Use SD for educational contexts where students need to build proofs from basic rules. Use SD+ for practical analysis where efficiency matters.

2. **Equivalence vs. Derivation**: Equivalence rules (Com, Assoc, etc.) can be applied bidirectionally within the stated propositional system. Derivation rules have direction and may require subproofs.

3. **Checking Validity**:
   - For propositional logic: Truth tables (small formulas) or formal derivation
   - For predicate logic: Derive the conclusion to establish validity, or exhibit a model of the premises with false conclusion to refute it. A single confirming model does not establish validity.
   - For modal logic: Name the system. A countermodel must obey its frame conditions.

4. **Beyond These Rules**: Natural language reasoning often employs patterns not captured here (analogical, abductive, probabilistic). In such cases, formalize as closely as possible and note the informal elements explicitly.

---
