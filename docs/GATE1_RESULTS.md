# Gate 1 results: does AI beat the simple solution?

Last updated: 2026-11-28 (baseline fix and re-run; first version 2026-11-01). Task: extract bill line items, totals and the EOB patient amount, then run the deterministic checks. All documents are synthetic (`backend/app/synthetic.py`). Reproduce with the commands at the bottom.

## Verdict: AI does NOT beat the improved baseline on extraction; a small end-to-end edge remains

The plan required AI to reach line F1 >= 0.90 **and** beat the baseline by >= 10 points.

- **Line F1:** after the 2026-11-28 baseline fix, the deskewed OCR + regex baseline scores **0.985** and Gemini **0.961** on the same 31 hard cases. The baseline is now ahead by 2.4 points, so the criterion is clearly not met.
- **End-to-end flags:** Gemini gets the flags exactly right in 31 of 31 cases vs 29 of 31 for the baseline. Both find all 23 injected errors. Gemini raises 0 false alarms on 8 clean bills, the baseline 1. Those are differences of one or two synthetic cases, too few to call a real advantage.

So on this synthetic test, a carefully built non-AI pipeline matches or beats Gemini. What Gemini still offers is that it needs no per-format rules: the baseline only caught up after a rule was written for an OCR effect seen in these exact documents, and a new layout could break it again. That is a plausible benefit, but it is **not measured** here.

### How the verdict changed

On 2026-11-01 the deskew baseline scored line F1 0.914 and Gemini looked clearly better end to end (flags exact 100% vs 77%, false alarms 0/8 vs 4/8). Most of the baseline's misses had one cause: OCR merged a long date with the code next to it (`Apr 28, 2026G5213`) or dropped the space after the comma (`Mar 5,2026`), so the code pattern failed. Fixing that one parsing problem (2026-11-28) moved the baseline to the numbers above. The earlier gap reflected a weak baseline, not an AI advantage.

The owner chose to continue as a portfolio project (2026-10-31) and waived user interviews. Demand is **not validated**.

## Easy set (uniform, clean layouts)

| Extractor | Cases | Line F1 | Flags exact | Injected found | False alarms (clean) |
|---|---|---|---|---|---|
| OCR + regex | 32 | 1.000 | 1.00 | 24/24 | 0/8 |
| Gemini 2.5 Flash | 8 | 1.000 | 1.00 | 6/6 | 0/2 |

Clean, uniform documents are fully solved by free OCR + regex. No AI needed here.

## Hard set (seed 21): the same 31 cases for all extractors

Hard mode adds three date formats, three code formats, thousands separators, wrapped descriptions, payment and adjustment rows, page tilt, blur, noise and JPEG damage. Gemini completed 31 of 32 cases (case_027 was scored after the first report; case_031 is still unscored). All extractors are scored on the same 31, with 103 bill lines.

| Extractor | Line precision | Line recall | Line F1 | Flags exact | Injected found | False alarms (clean) |
|---|---|---|---|---|---|---|
| OCR + regex (plain), 2026-11-01 | 1.000 | 0.524 | 0.688 | 0.613 | 21/23 | 6/8 |
| OCR + regex (plain), 2026-11-28 | 0.986 | 0.660 | 0.791 | 0.742 | 22/23 | 4/8 |
| OCR + regex + deskew, 2026-11-01 | 1.000 | 0.825 | 0.904 | 0.742 | 22/23 | 4/8 |
| **OCR + regex + deskew, 2026-11-28** | 0.990 | 0.981 | **0.985** | 0.935 | 23/23 | 1/8 |
| Gemini 2.5 Flash | 0.961 | 0.961 | 0.961 | 1.000 | 23/23 | 0/8 |

The 2026-11-01 rows are kept for comparison; they are the same OCR output parsed by the earlier rules. No extractor invented an amount.

### What each approach gets wrong

- **Plain baseline:** page tilt pushes amounts out of line with their dates, so lines are still dropped, totals look wrong, and clean bills get false "sum mismatch" flags.
- **Deskew baseline (2026-11-28):** 101 of 103 lines right. One line was missed because OCR read `SYN` as `6YN` and merged it with the date; that missing line caused the one false alarm (case_004). One code was read as `19243` instead of `J9243`. No rule was added for these, to avoid fitting the baseline to single failures.
- **Gemini:** 99 of 103 lines right. 4 lines had altered codes: a dropped letter prefix three times (`A9326` became `9326`) and a leading zero added once (`80603` became `080603`). Amounts were correct, but silently changed values are a real risk, so the UI tells users to verify against the original.

## End-to-end check on the real stack (2026-11-01)

One synthetic pair with a known duplicate charge went through upload, MinIO, MongoDB, Redis, Celery, Gemini and the checks. The duplicate was found in about 9 seconds with no false flags, and the case, files and queue entries were confirmed in MongoDB, MinIO and Redis. This also surfaced a bug: the cited evidence was the word "bill" instead of the printed row. It is fixed (schema description plus a guard that labels reconstructed text), and a re-run cited the real rows.

## Quota and speed

- Free tier for `gemini-2.5-flash`: **20 requests per day**, and retries on 503 count against it. One request per case, so about 20 cases per day at best.
- Gemini: median about 12 s per case. Baseline: about 18 s per case on this CPU, almost all OCR.

## Caveats

- All data is synthetic and written by me. Real bills vary more.
- I built the hard set after seeing the baseline score 100% on the easy set, which risks favouring AI. The deskew baseline was also added after seeing the plain baseline fail. Both were one-pass changes made in the open, but treat the numbers as a stress test, not an estimate of real-world accuracy.
- Small samples: 31 cases, 8 of them clean. The first 18 Gemini results were produced before the evidence-citation fix. That change touched only the `source` text, not the extracted values.
- One hard case (case_031) is not scored for Gemini because of an API error.
- The 2026-11-28 baseline fix was written after looking at the baseline's failures on this same hard set. It is a general parsing rule (a code may follow a date with no space), not a per-case patch, but it still favours the baseline on these documents, just as the hard set was built after seeing the easy one.
- No real documents were used. Free-tier terms say not to send personal or health data.
- User demand is not validated (Gate 2 waived).

## Next steps

1. Run Gemini on case_031 when the quota allows.
2. Measure the "no per-format rules" claim directly: a fresh synthetic set with layouts neither extractor has seen, scored without changing the baseline first.
3. Decide, as the owner, whether the project still meets the workspace rule that AI must beat a simpler baseline.

## Reproduce

```
cd backend
python -m app.synthetic ../data/generated/gate1 32 7
python -m app.synthetic ../data/generated/gate1_hard 32 21 hard
python -m app.evaluate ../data/generated/gate1_hard --extractor baseline
python -m app.evaluate ../data/generated/gate1_hard --extractor baseline_deskew
python -m app.evaluate ../data/generated/gate1_hard --extractor gemini --limit 32
```

Raw per-case reports are written to `data/eval/` (git-ignored).
