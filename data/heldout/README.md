# Held-out evaluation set

30 claims used **only to measure** VeriClaim, never to tune it. The 4 official
cases in `../synthetic-dataset/` are the development set.

| File | Content | Written by |
|---|---|---|
| `LABELLING_RULES.md` | How each expected label is decided, from the contract | Written first, before any run |
| `policies.json` | 8 policies (premium, standard, basic; one expired, one recent) | Synthetic |
| `scenarios.json` | The true facts of each claim + its expected label | Synthetic, fixed before any run |
| `expected-results.json` | Labels in the official format + expected payout | Generated from `scenarios.json` |
| `descriptions.csv` | Customer descriptions (Darija, French, Arabic, English) | **A human writer**, without seeing the system's output |

How realistic it is:

- **Photos:** real damaged-car photos from the VehiDE test split (Apache 2.0),
  never used to train the vision model.
- **Quotes:** PDF repair quotes in a French garage format (parts, labour hours x
  rate, VAT 20 %, totals). Garage names are fictional and every document is
  marked "document synthetique".
- **Descriptions:** written by a person in the way customers actually write.
- **Case mix:** mostly ordinary claims (13 covered), then missing or unusable
  documents and unclear stories (9 human review), exclusions and expired or
  insufficient policies (4 not covered), and suspicious claims (4 fraud review),
  including a decoy that has only soft signals and must **not** go to fraud review.

Freeze rule: once `descriptions.csv` is filled, nothing in VeriClaim (keywords,
thresholds, weights, rules) is changed because of a held-out result. Failures
are reported as they are.

Known limitation: the system cannot tell from a real photo which side of the car
it shows, so photo-vs-description zone checks only work on captioned images.
