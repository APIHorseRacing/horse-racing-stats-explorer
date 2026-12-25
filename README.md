# Horse Racing Stats Explorer

**Trainer, jockey and course statistics in your terminal: A/E against the market, ROI at starting price, and a plain answer on whether a number is signal or noise.**

A zero-dependency Python CLI over the [Horse Racing API](https://apihorseracing.com) statistics endpoints. It covers races from 2017 across Britain, Ireland, France, the United States and seven more jurisdictions.

**Get a key:** [apihorseracing.com](https://apihorseracing.com). You can sign in free, but the statistics this tool reads need the **Complete + Analyst** plan ([pricing](https://apihorseracing.com/pricing)).

## Quick start

```bash
git clone https://github.com/APIHorseRacing/horse-racing-stats-explorer && cd horse-racing-stats-explorer && python3 explorer.py
```

You need Python 3.8 or newer, and nothing else to install. The first run asks for your key once, checks it and saves it. It then shows the dashboard: what each price band returned in Britain over the last twelve months, and the busiest trainers ranked by A/E.

<img width="912" height="682" alt="image" src="https://github.com/user-attachments/assets/8893d2b7-c16f-4013-9fe9-a63add434924" />

## What it shows

| Command | What you get |
| --- | --- |
| `trainer "P F Nicholls" --by course` | A yard's runs, wins, A/E with its 95% range, level stakes and ROI, split any of 16 ways |
| `jockey "R L Moore" --by sp_band --last 3y` | The same for a rider, over any window |
| `course Ascot --by trainer --min-runs 50` | Everything run at a track, or who does well there |
| `owner Godolphin --by trainer` | The same block for an owner |
| `leaders jockey --region IRE --significant` | Rank trainers, jockeys, owners, sires or courses by A/E, with filters for run type, going, field size and price band |
| `market --view sp` | The baseline: what each price band has returned (also `--view movers`, `layoff`, `overround`) |
| `holdout --by trainer --split 2024-01-01` | Find what beat SP before a date, then test it on the period after (also `--trainer NAME --by course`) |
| `draw Chester --distance 5f` | Draw bias in low, middle and high thirds of the field, with the distances raced there (`--stalls` for each stall) |
| `going Ascot` | Results by going as published, plus how favourites have done at the track |
| `compare trainer "P F Nicholls" "D Skelton" --by year` | Two trainers, jockeys, courses or owners side by side, row by row |
| `find Nicholls --type trainer` | Names to ids, busiest first |
| `status` | Your plan, quota used this month, and archive coverage |

Every stats command takes `--from`, `--to`, `--last 12m`, `--min-runs`, `--sort a_e|roi|runs`, `--top` and `--csv`. Run any command with `--help`.

### Filtering

- **Date range:** `--from 2022-01-01 --to 2023-12-31`, or `--last 90d`, `--last 12m`, `--last 3y`. The default is the whole archive, from 2017-01-01 to today.
- **Jurisdiction:** `--region GB`, `IRE`, `FR`, `USA` and others. The values come from the API's `/v1/reference`.
- **Minimum runners:** `--min-runs 30` is the default for breakdowns and `200` for leaderboards. The API's own guidance is 30 for anything you want to believe and 100 for anything you would act on.

### CSV

Add `--csv` to write every row, not just the ones printed, to `data/exports/`, or name a file with `--csv out.csv`. The columns are the API's standard block, with the 95% range split into `a_e_low` and `a_e_high`.

<img width="826" height="554" alt="image" src="https://github.com/user-attachments/assets/d5a77c41-46e4-457f-bf5c-2118a203585e" />

## Reading the numbers

- **A/E** is actual wins divided by the wins the starting prices implied. The implied chances are normalised so each field sums to one. Above 1.00 means winning more often than the market expected.
- **95% range** comes from the API with every A/E. A figure only counts when that range excludes 1.00. The `reading` column says `beat SP`, `below SP`, `no edge shown`, or `too thin` when there are too few expected winners to say anything.
- **Level stakes and ROI** assume one point on every runner at SP, with no commission. Almost everything loses, because the book is over 100%. So each view also prints the market baseline for the same window.
- **The chance line** under every breakdown counts how many rows are significant against how many would be by luck alone at 95%. Split a yard across sixty courses and about three will look special by chance. When the count is near chance, treat a standout as a hypothesis and test it on a later period with `--from`.

### Out of sample, in one command

The honest test of any pattern is whether it survives a period it was not found in. `holdout` asks the same question twice. First it runs from the start of the window to the day before `--split`, and keeps the rows that were significant. Then it runs from `--split` onward and checks those rows again, marking each `held up`, `same side, not significant`, `gone`, `reversed` or `not in second period`. The last line compares how many held up with how many would have held by chance alone. Most things disappear: that is the check working.

## Sample

This is real output from the API on 2026-09-24: `market --last 12m` for Britain.

```
╭──────────────────┬────────┬───────┬───────┬──────────┬──────┬───────────┬───────────┬────────┬───────────────╮
│ sp band          │   runs │  wins │  win% │      exp │  A/E │ 95% range │   P/L pts │    ROI │ reading       │
├──────────────────┼────────┼───────┼───────┼──────────┼──────┼───────────┼───────────┼────────┼───────────────┤
│ odds-on to evens │  2,347 │ 1,288 │ 54.9% │ 1,165.07 │ 1.11 │ 1.04-1.17 │    -245.4 │ -10.5% │ beat SP       │
│ 5/4 to 3/1       │ 12,639 │ 3,503 │ 27.7% │ 3,300.31 │ 1.06 │ 1.03-1.10 │  -1,856.3 │ -14.7% │ beat SP       │
│ 7/2 to 7/1       │ 23,599 │ 3,253 │ 13.8% │ 3,274.88 │ 0.99 │ 0.96-1.03 │  -5,093.7 │ -21.6% │ no edge shown │
│ 15/2 to 15/1     │ 22,420 │ 1,450 │  6.5% │ 1,594.92 │ 0.91 │ 0.86-0.96 │  -6,493.5 │ -29.0% │ below SP      │
│ 16/1 and bigger  │ 31,378 │   646 │  2.1% │   787.82 │ 0.82 │ 0.76-0.88 │ -12,749.0 │ -40.6% │ below SP      │
╰──────────────────┴────────┴───────┴───────┴──────────┴──────┴───────────┴───────────┴────────┴───────────────╯
  4 of 5 testable rows are significant at 95%; about 0.2 would be by chance alone.
```
<img width="921" height="864" alt="image" src="https://github.com/user-attachments/assets/f4ac3da8-ec01-4f77-8b54-0e16301dd3a0" />

That table is the favourite-longshot bias: the longer the price, the worse the return. Every other figure in the tool should be read against it.

`draw Chester --distance "5f 15y"`, from 2017 to 2026-09-24. This is real output from the API on 2026-09-24:

```
╭────────┬──────┬──────┬───────┬───────┬──────┬───────────┬─────────┬────────┬───────────────╮
│ third  │ runs │ wins │  win% │   exp │  A/E │ 95% range │ P/L pts │    ROI │ reading       │
├────────┼──────┼──────┼───────┼───────┼──────┼───────────┼─────────┼────────┼───────────────┤
│ low    │  361 │   60 │ 16.6% │ 51.36 │ 1.17 │ 0.87-1.46 │  -106.5 │ -29.5% │ no edge shown │
│ middle │  395 │   37 │  9.4% │ 34.98 │ 1.06 │ 0.72-1.40 │  -116.8 │ -29.6% │ no edge shown │
│ high   │  438 │   21 │  4.8% │ 31.66 │ 0.66 │ 0.38-0.95 │  -224.9 │ -51.3% │ below SP      │
╰────────┴──────┴──────┴───────┴───────┴──────┴───────────┴─────────┴────────┴───────────────╯
```

The market already knows a low draw helps at Chester, and prices it. What it underrates is how badly a high draw does: those runners won a third fewer races than their prices implied.

`holdout --by trainer --split 2024-01-01`, for GB. This is real output from the API on 2026-09-24:

```
╭───────────────┬───────┬──────┬───────────┬───────┬──────┬───────────┬────────┬────────────────────────────╮
│ trainer       │  runs │  A/E │     range │  runs │  A/E │     range │    ROI │ second period              │
├───────────────┼───────┼──────┼───────────┼───────┼──────┼───────────┼────────┼────────────────────────────┤
│ C Appleby     │ 2,617 │ 1.13 │ 1.05-1.21 │   921 │ 1.13 │ 1.00-1.27 │  -6.4% │ same side, not significant │
│ A Watson      │ 4,085 │ 1.11 │ 1.03-1.20 │ 1,646 │ 0.99 │ 0.85-1.14 │ -29.9% │ gone                       │
│ W J Haggas    │ 4,932 │ 1.09 │ 1.02-1.16 │ 2,140 │ 1.05 │ 0.95-1.15 │ -13.6% │ same side, not significant │
│ P F Nicholls  │ 4,588 │ 1.07 │ 1.00-1.13 │ 1,471 │ 1.00 │ 0.88-1.11 │ -27.6% │ gone                       │
│ J & T Gosden  │ 4,940 │ 1.07 │ 1.00-1.13 │ 1,618 │ 1.04 │ 0.93-1.15 │ -16.5% │ same side, not significant │
│ D M Loughnane │ 2,973 │ 0.83 │ 0.72-0.95 │ 1,209 │ 0.94 │ 0.75-1.13 │ -33.8% │ same side, not significant │
│ M J Attwater  │ 2,213 │ 0.82 │ 0.67-0.96 │   973 │ 0.89 │ 0.66-1.11 │ -33.0% │ same side, not significant │
╰───────────────┴───────┴──────┴───────────┴───────┴──────┴───────────┴────────┴────────────────────────────╯
  0 of 7 held up out of sample. If none were real, about 0.2 would hold by chance (2.5% each, same side).
```

Seven trainers beat or trailed their prices significantly from 2017 to 2023. None of them held up from 2024 on. That is not a failure of the tool; it is the tool doing its job.

## How it behaves

- **The key:** it is read from `AHR_KEY` in the environment if set. Otherwise it is asked for once, checked live, and saved to your user config folder (`~/.config/horse-racing-stats-explorer/key`, or `%APPDATA%` on Windows), never inside the repo. It is sent only in the `X-API-Key` header.
- **Checked up front:** every run first calls `/v1/account/usage`, which does not count against your quota. A bad key or the wrong plan stops the run before any other request.
- **Paced:** requests are spaced from your plan's per-minute rate with 10% headroom, and slow down before `X-RateLimit-Remaining` reaches zero. Only `rate_limited` (after `Retry-After`) and `server_error` (once) are retried. Plan refusals are shown, never retried.
- **Cached** under `data/cache`. A range that ended more than three days ago is kept for good, because a settled race never changes. A range reaching today is refreshed after six hours. `cache --clear` empties it, and `--no-cache` skips it for one run.
- **Spinner:** it only animates in an interactive terminal. Set `HRSE_PLAIN=1` (or `NO_COLOR=1` for plain text as well) when output goes to a log, and each step prints as one line.
- **Reads only the public API.** Nothing here touches a database, and nothing here predicts a race. Every figure describes races that have already run.

## Links

- [Statistics documentation](https://apihorseracing.com/documentation#statistics)
- [Pricing](https://apihorseracing.com/pricing): statistics are on Complete + Analyst
- [PHP client](https://github.com/APIHorseRacing/horse-racing-api-php) and [SDK](https://github.com/APIHorseRacing/horse-racing-api-sdk) for races, racecards and results
- [Support](https://apihorseracing.com/support)

## Licence

MIT. See [LICENSE](LICENSE).

**Get your key at [apihorseracing.com](https://apihorseracing.com).**
