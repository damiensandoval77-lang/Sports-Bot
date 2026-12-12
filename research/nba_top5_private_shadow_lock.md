# Private NBA Top 5 shadow lock

This is an executable cache-only capture, not a production feature or a
request to a provider. It locks the original confidence rank, original
Top 5, one-per-player rank, and its Top 5 from the same eligible universe.
It never posts picks, changes official grades, or spends credits.

## Run before first league tip

From the checkout containing this module:

```sh
python -B -m iphone_bot.nba_top5_private_shadow --source-root /path/to/current-archive-checkout
python -B -m iphone_bot.nba_top5_private_shadow \
  --source-root /path/to/current-archive-checkout \
  --private-dir /path/to/dot-private-owner-only-state
```

The first command is a dry run. The second requires an owner-only
persistent location outside all Git trees. Never pass a public checkout,
an Actions artifact, or a shared path. The command uses its real current
clock and today's Eastern slate; the CLI cannot supply a backdated time.
It confirms the same complete fixture list and earliest tip in the current
and season caches, including any game without a model line. A split or
changed schedule blocks the lock.

The active native all-market probability export must explicitly bind the
current authentic PrizePicks model-input cache's timestamps. For each
eligible forecast, match the exact fixture, provider, player identity,
market, line, and quote timestamp to both available standard sides.
Quotes must be at most 90 minutes old; alternate, one-sided, ambiguous
and unpriced lines cannot fill gaps. Selected More, Less and Push
probabilities must be internally consistent and versioned. These are
research scores, not calibrated probabilities, and no cutoff is tuned.

The command atomically creates one owner-only file per Eastern slate only
when it has eligible candidates. It verifies the first-tip cutoff again
before creation. A later run can report the existing lock's redacted
receipt but can never replace it. The private JSON contains timestamped
candidate receipts, input hashes, and the four rank lists by receipt ID.
No quotes, probabilities or per-player data are printed, uploaded,
pushed, or stored by the public Actions workflow. The workflow has a
read-only token and does not use a provider or install project packages.
A Dot-owned pre-slate scheduler, not the public Actions runner, must
invoke private persistence.

Initial verification: six tests passed, including a synthetic successful
private write and no overwrite/cutoff races. At the actual 17:02 UTC
December 12 check on main revision
`e88b398ed0ab2b280d8b78a94beaa843e66db6c8`, eight games were scheduled,
with first tip at 22:00 UTC and no fresh verified standard quote cache.
The check returned a blocked status, made zero provider requests, and
created no per-player file. A blocked or late run is not a frozen deck.
