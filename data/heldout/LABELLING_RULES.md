# Held-out set: labelling rules

Written **before** the held-out claims were run through VeriClaim. Every
expected label in `expected-results.json` is derived from these rules and the
synthetic contract (`../synthetic-dataset/contracts/auto-policy-synthetic.md`),
never from the system's output. Once the descriptions are written, the set is
**frozen**: no rule, keyword or threshold is changed because of a held-out result.

## 1. Coverage decision

| Situation (true facts of the scenario) | decision | route | clauses |
|---|---|---|---|
| Incident date outside the policy dates | `not_covered` | `automatic` | C-01 |
| Event explicitly excluded (mechanical failure) | `not_covered` | `automatic` | C-02 |
| Collision on a policy without `collision_damage` | `not_covered` | `automatic` | C-01 |
| Two or more independent material contradictions, or one plus soft signals (see 3) | `undetermined` | `fraud_review` | C-01, C-04 |
| Description does not match the declared type, or describes an event the contract does not address (fire, flood...), or a type with no clause (theft, glass) | `undetermined` | `human_review` | C-03 |
| A required document is missing or unusable (no quote, no photo, unreadable quote, unusable photo) | `undetermined` | `human_review` | C-03 |
| One material contradiction alone, or a small mismatch (amount 5-50 % above the quote) | `undetermined` | `human_review` | C-01 |
| Everything present, consistent, covered | `covered` | `automatic` | C-01, C-05 |

Rows are applied top to bottom; the first that fits gives the label.
Exclusions come before fraud: when nothing is paid, there is nothing to protect.

## 2. Payout (covered claims only)

`eligible = max(0, min(amount claimed, quote total incl. VAT) - deductible)`.
One event = one claim = one deductible. A payout of 0 (quote below the
deductible) is still `covered` / `automatic`.

## 3. Material contradictions and fraud risk

A **material contradiction** is a clear disagreement between two documents that
are both present (C-04):

- quote dated before the incident;
- amount claimed more than 1.5 x the quote total;
- damaged zone in the description different from the zone in the quote;
- photo taken before the incident (EXIF).

**Soft signals** (never enough alone): vague or hedged description; policy started
less than 6 months before the incident; photo already used in an earlier claim
(counts as medium).

Fraud risk label:

- `high`: two material contradictions, or one plus a duplicate photo or soft
  signals adding up to the review threshold, or duplicate photo plus two soft signals;
- `medium`: exactly one material contradiction and nothing else;
- `unknown`: no repair quote available, nothing suspicious otherwise;
- `low`: everything else.

A missing document is **never** a fraud signal (C-03).

## 4. What a description writer must not do

The person writing the customer descriptions (Darija, French, Arabic, English)
follows the brief of each scenario (what happened, where) but writes freely,
the way a real customer would. They do not look at VeriClaim's output and do
not change a description after a run.
