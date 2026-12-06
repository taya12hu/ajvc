# Eval

The eval checks the agent's facts against facts **you** collect by hand. There are no numbers in this repo until you do this.

## 1. Fill in `labels.csv`

Pick 5 companies the agent has run on. For each, open its ajvc profile page and its own website **yourself** and write down what they actually say. Aim for ~30 rows in total.

| column | what to put |
|---|---|
| `company_slug` | slug from `backend/seed/portfolio.json`, e.g. `dialflo` |
| `field` | one of: `website`, `what_they_do`, `target_customers`, `founder`, `founded_year`, `headquarters`, `product`, `open_role`, `news` |
| `value` | the correct value, in plain words. For founders: `Name - role` |
| `source_url` | the page where you read it |
| `labelled_by` | your name |
| `notes` | anything odd, e.g. "two pages disagree" |

One row per fact (two founders = two rows). Only label things a page actually states; don't label from memory.

Example row (shown here only, **not** in the CSV):

```
dialflo,founded_year,2024,https://www.ajuniorvc.com/portfolio-companies/dialflo,Tanya,
```

Tip: label **before** you look at the agent's output, so you aren't influenced by it.

## 2. Run it

```
python eval/run_eval.py                 # scores approved facts
python eval/run_eval.py --all-proposed  # scores everything that passed the quote check
```

It writes `eval/report.md` with precision, coverage, quote-check rejections, and every match or mismatch line by line. Matching is lenient text overlap, so read the lines before trusting the numbers.
