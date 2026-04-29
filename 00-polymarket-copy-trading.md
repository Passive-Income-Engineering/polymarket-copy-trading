# My first trading bot was wrong from the premise

It is 11:25 UTC on April 3rd, 2026, and my first trading bot has been losing the same argument with Polymarket for ninety minutes straight. Every thirty seconds it wakes up, picks a wallet it thinks is a genius, reads that wallet's last trade, and tries to mirror it. Every thirty seconds Polymarket comes back with the same response:

```
PolyApiException[status_code=400,
  error_message={'error': 'not enough balance / allowance:
   the balance is not enough -> balance: 2172778,
   order amount: 11960000'}]
```

Two dollars and seventeen cents. That is what the wallet has left in spendable dollars. The rest is locked up against orders Polymarket's matching engine has accepted but that my bot has no clean model of. The wallet had two hundred and sixty dollars in it the evening before. At 13:35 UTC I reorganise my filesystem, the bot cannot find its state file at its new path, and it dies a second, cleaner death:

```
[monitor] ERROR Error in monitor cycle:
  [Errno 2] No such file or directory:
  '/Users/.../.agents/trading-agent/src/../state.json'
```

That is the end of the first trading bot I ever wrote. Net result over the overnight: up at times, down at others, all on very small positions, closing the book down about eighteen dollars on a two-hundred-sixty-dollar bankroll. The money does not matter. What matters is that the bot was wrong from the premise — before I wrote a line of code — and it took me the full overnight plus the next week of reading to understand *why*. This post is that why. Every rule I now run my fleet by — paper-first, reconcile against the venue, systems thinking does not substitute for market knowledge — comes out of it.

## Why copy-trading sounds like free money

I want to take the idea seriously, because the reason I built it is the same reason you are reading this and quietly thinking *wait, that actually sort of makes sense though*.

Polymarket is a prediction market. People bet on whether Pete Hegseth will still be Secretary of Defense in December, or whether SGA wins MVP, or how many tweets Elon Musk posts in a given week. Each market has two sides, YES and NO, each with a price that trades between zero and one dollar. At resolution, the winning side pays out one dollar per share and the losing side pays out zero. So if YES is trading at 0.77, the market is pricing a 77% chance of yes, and a YES share is worth 77 cents today because it is worth one dollar if right and zero if wrong.

The pitch that seduced me: every prediction market has a public leaderboard, ranked by total profit. The top names have made four, five, six million dollars over the last month. Their wallets are public, their trades are public, their entries and exits are public, Polymarket exposes all of this through an API with no authentication. So: copy them. They do the work. They have the information, the conviction, the political contacts, the sports sense. I just mirror their trades in miniature with my thousand-dollar bankroll and take a scaled version of their profits.

It is the kind of idea that sounds better the more you think about it, which is the warning sign I did not yet know how to read. It has the right shape: concrete, buildable in a weekend, free data, documented API. And — this is the part I want to be honest about — it flatters the engineer in me. I do not need to understand politics or basketball or Elon. I just need a polling loop, a sizing function, and a safe order wrapper. Markets become an engineering problem and my complete lack of market intuition becomes a feature, because the whole point is that the wallets I am following already have the intuition I lack.

This is the oldest story in finance, told by someone who has never read any finance. The rest of this post is the universe explaining why.

## What I built

The code is in `src/` off the repo root, about five hundred lines of Python, no websockets, pure HTTP polling, built on `py_clob_client` — the Python SDK for Polymarket's on-chain order book. (The order book is the same structure as a stock exchange. Traders post buy orders at prices they are willing to pay and sell orders at prices they are willing to accept, and the venue matches them. The "on-chain" part just means the book runs on the Polygon blockchain instead of on a company's servers.)

The flow, in one paragraph. A `discover` command hits `data-api.polymarket.com/v1/leaderboard?timePeriod=WEEK&orderBy=PNL` and pulls the top wallets of the week. A set of "quality filters" — fifty-plus trades, five-plus percent return on capital, active in the last seven days — is supposed to separate the skilled from the lucky. Twenty wallets survive: ten for a `FastStrategy` that follows the weekly leaderboard, ten for a `LongStrategy` that follows the monthly one. A `run-multi` command enters a thirty-second polling loop: for each wallet, fetch their five most recent trades, diff against a state file to find what is new, and for each new trade, issue a Fill-And-Kill order — the kind that either fills immediately at my limit price or gets cancelled, nothing left resting on the book — on the same token at the same price, with a 0.5% price buffer to absorb small movements between decision and execution. Hard caps: $15 per trade, 5% of bankroll per trade, 30% of bankroll in total exposure. Exits fire when a majority of the wallets who opened a position have sold it.

I did not test any of this on fake money first. I funded the wallet with $260 of real USDC (a dollar-pegged stablecoin) on Polygon, launched the bot with `nohup caffeinate -s python -u src/main.py run-multi &`, closed the laptop, and went to sleep.

## Five fallacies in the thesis

The bugs are funny and I will get to them. But the fallacies are where the real damage lived, because every bug could have been fixed and the bot would still have lost money. These are in rough order of how long each took me to see.

**Fallacy one: a profit leaderboard is a skill signal.** It is not. It is a survivor filter. Prediction-market outcomes are binary — every bet is a coin flip with a price attached — which means individual bets have huge variance, and variance accumulates slowly. Say one trader has a genuine three-percent edge (meaning, over many thousands of bets, they win about three cents of profit per dollar wagered) and another trader has zero edge and is just flipping coins at prices. Over fifty bets, the profit distributions of the two traders overlap almost entirely — the coin-flipper might well outperform the skilled trader on any given week by pure chance. The top of a weekly leaderboard is populated, almost by construction, by the people who got lucky this week. The names rotate week over week because next week's noise picks a different set of lucky people. Look at what my filter actually produced: `sovereign2013` with $1.46M in profit on $37k of volume — a 39× return in a single week. That is not skill. That is one long-odds bet that paid off, rolled once or twice. The filter saw "50+ trades, 5%+ return" and stamped it `QUALIFIED`. The filter did not, and could not, distinguish skilled from lucky-this-week. The closest thing to a real skill filter would measure each trader's bets against what actually happened — did their 70%-confidence YES bets win 70% of the time, across hundreds of resolved markets? That is a statistics project, not an afternoon's filter. `discover.py` pretended otherwise.

**Fallacy two: the top wallets are the skilled ones.** Even the ones that look defensible on paper — $3.6M profit on $1.9M of volume, $4.6M on $10.9M — tell you nothing about *where the edge came from*. On a public pseudonymous market, big profit can mean real research, a political operator with genuine information about Hegseth's week, a sports sharp with injury info, or a fund with size and conviction. Nothing about the profit number separates those. And the one group I know I was *not* catching is the one I actually wanted: the research-driven small-size bettor who takes hundreds of careful positions at a three-cent edge and earns $20k a month on half a million dollars of volume. That bettor does not crack a dollar-profit top fifty. They are structurally invisible to the filter I wrote. The serious quants on Polymarket are hidden on purpose — splitting across multiple wallets, sitting well below the whale cutoff (a "whale" being trader-slang for a very large account), specifically so that bots like mine do not pile into their orders and move the price against them. Public leaderboards surface people who either do not mind being seen or are too big to hide. Those are different populations than "skilled."

**Fallacy three: you can capture someone else's edge by mirroring their trades.** Even if the filter had worked. Even if it had found a genuine researcher. Their edge is in the research they did *before* placing the bet. By the time their fill appears in the public trades feed and my thirty-second poll picks it up, the price has already moved to reflect their order. I am paying **slippage** — the gap between the price I wanted to trade at and the price I actually get, caused by the order book moving while my order is in flight — to chase a level that just moved away from me specifically because of the person I am trying to copy. Copy-trading converts someone else's research into my latency problem, and I have no latency advantage against anyone. This is true of every copy-trading strategy on every venue ever built, but it is especially brutal on prediction markets where books are *thin* — meaning there may only be a few hundred dollars of orders resting near the current price — so a single whale entry consumes most of the available liquidity and moves the price noticeably in one go.

**Fallacy four: ten wallets is ten signals.** It is not. Top-of-leaderboard traders are at the top of the leaderboard *because* they are in the same two or three narrative markets that are moving this week — the Hegseth story, the MrBeast story, the Elon tweet count. Within three minutes of news breaking, eight of my ten `FastStrategy` wallets fired into the same token. Then my ten `LongStrategy` wallets, which *overlap heavily* with the weekly list because high-profit monthly traders are mostly high-profit weekly traders with a longer denominator, fired the same signal again. What I had called "diversification across ten sources" was one signal being counted up to twenty times. The per-trade size caps do not save you here, because the caps are per-trade, not per-signal: twenty trades of fifteen dollars each is three hundred dollars of exposure to one thesis, which is every dollar I had.

**Fallacy five: systems thinking substitutes for market knowledge.** I built this bot *specifically because* I thought the engineering would insulate me from needing to understand markets. The engineering was fine. The market ate me anyway, because the strategy itself was incoherent in ways no amount of clean code could fix. A good polling loop over a bad thesis is a fast way to lose money carefully. If you take one thing from this post: no engineering is load-bearing if the thesis is wrong. The thesis is the load-bearing thing.

## Seven bugs in the implementation

And then, because fallacies alone would be too neat, there were the bugs. In roughly the order they would have bitten if fallacy five hadn't already been chewing.

**Bug one: the "quality filter" references an undefined variable.** In `discover.py`, the branch that explains *why* a wallet was rejected reads `elif consistency < MIN_CONSISTENCY`. There is no `MIN_CONSISTENCY` in `src/config.py`. The actual config key is `MIN_CONSISTENCY_TRADES_PER_DAY`. The code runs because that rejection branch only triggers when a wallet fails the filter — and my filter was loose enough that almost every candidate passed. It was one `NameError` away from crashing on the first borderline wallet.

**Bug two: every wallet has the same consistency score.** Every entry in `wallets.json` has `consistency: 100.0` and `avg_trade_size: 68.75021814` — identical, to eight decimal places, across traders with wildly different profit profiles. The time-span calculation in `calculate_wallet_quality` has a loop structure that picks timestamps from the same position in the same list, so the computed span degenerates to a constant and the "consistency" score becomes noise. The quality filter did not filter quality. It filtered on dollar profit and trade count, which is what I was explicitly claiming not to do.

**Bug three: fill reconciliation reads a field that does not populate.** After each order, a helper queried Polymarket for how much of the order had actually filled by reading a response field called `takerFilledAmount`. That field returned `0.0` for every single one of the 130 successful orders in `trades.log`. The bot's internal view of what it owned slowly drifted from what the wallet actually held on Polymarket. Entries and exits still happened — the bot bought, the bot sold, the bot won some and lost some — but the drift meant the bot was increasingly making decisions from a stale map of its own positions. Reconciling against the venue (ask Polymarket what I own, don't trust my own notes) is now the first thing every bot I write does on startup.

**Bug four: sponsor amplification.** Per-trade sizing caps assume trades are independent. They are not. Ten correlated wallets firing the same signal through two overlapping strategies produces up to twenty orders on the same token inside a one-to-three-minute window. `trades.log` has stretches where eighteen orders on the Hegseth YES token hit Polymarket inside three minutes, all buys, all chasing the same whale move that triggered the signal.

**Bug five: Fill-And-Kill orders against a post-whale book.** My orders were placed at the whale's trade price plus a 0.5% buffer, Fill-And-Kill meaning fill now at my limit or cancel. The problem: the "whale's price" was the price printed on a trade that, by definition, just consumed the orders resting at that price. By the time my order hit, the best available price had moved. Either my order did not fill at all (price moved more than 0.5% away) or it filled at the worst possible moment — the instant when the book had been freshly stripped and before anyone else had posted new orders to replace it. Pick your poison.

**Bug six: the bot's idea of "balance" did not match Polymarket's.** The bot's `get_balance()` sums (current value of open positions) + (spendable USDC in the wallet). That is a reasonable "total bankroll" number. But Polymarket's order engine only cares about *free, unlocked cash*, and orders that the matching engine has accepted lock up cash in the window between acceptance and settlement. The bot thinks it has balance; Polymarket says "not enough." The log shows `Cycle: Balance=$241.01, Exposure=$0.00` and, a second later, a twelve-dollar order rejected with `balance: 2172778`. Two dollars seventeen cents actually spendable, versus a bot that thinks it has two hundred and forty-one. Nothing in the bot modelled the gap.

**Bug seven: state stored at a path relative to `__file__`.** The state file lives at `os.path.join(os.path.dirname(__file__), '..', 'state.json')` — a path computed from the source file's location. When I moved the project directory mid-run, the resolved path no longer existed, and the bot crashed out with `No such file or directory`. No atomic writes, no backup, no reconciliation against the venue on startup — if the file is gone, so is the bot's memory. This is how it died.

## What I know now

Three rules, stated as rules.

**Reconcile against the venue, not against your own notes.** The source of truth for what you own is the exchange's positions endpoint, queried fresh, after each order has settled. Treat your local state file as a cache of the venue, not as the ledger. Every bot I write now asks the venue what it owns on startup and on every restart before doing anything else.

**A dollar-profit leaderboard over a short window is a survivor filter, not a skill filter.** If you actually want to filter for skill, you need to score each trader's predictions against what actually happened in the resolved markets, and you need hundreds of resolved markets per trader before the number means anything. Anything less is variance wearing skill's clothes.

**No engineering is load-bearing if the thesis is wrong.** Every post in this series after this one is, in some sense, me learning and re-learning this one lesson in different registers. The thesis is the part you have to get right first. Everything downstream is plumbing.

## What came next

I spent the week after this bot turned dormant reading about how prediction markets actually work, instead of writing code. I learned how the order book really functions, what makes some kinds of markets structurally different from others, why the gap between the best buy price and the best sell price (the "spread") widens on less-traded markets, and why the people who consistently make money on these venues are usually not the ones betting on outcomes — they are the ones posting both a buy quote and a sell quote and earning the spread every time someone else trades against them. The general name for that role is market-making, and it is very different from directional betting.

When I came back to Polymarket, I was not trying to copy anyone. I was either trying to build probability estimates better than the current market price, or trying to sit on both sides of the book and collect the spread. Those became the next two bots in this series. They run on a server I do not have to `caffeinate`, and they write their positions down by asking the venue, not by trusting the order response.

## Gaps — I need the author to fill these

- **The winning stretch.** I have written this as "up at times, down at others, all on very small positions, closing the book down about eighteen dollars." If you remember a rough peak — *"up to about $280 by midnight"* — I would like to anchor that beat with a real number.
- **Run duration.** Asserted as sixteen and a half hours, from `2026-04-02 19:05 UTC` to `2026-04-03 13:35 UTC`, which is what `daemon.log` shows. Confirm no earlier run I am missing.
- **Paper vs. live.** I have asserted no fake-money phase — the absence of any simulation code in `src/` suggests that, and it fits the "caffeinate, close lid, sleep" story. Confirm.
- **Final balance.** Asserted as $242.85 from the last clean `Balance=$242.85` line in the log. Confirm that is the number you walked away with after any manual cleanup, not just what the bot reported before dying.
- **Directory move.** Last log line is a state-file not-found error at `/Users/.../.agents/trading-agent/src/../state.json`. I have written this as "I reorganised my filesystem." Confirm that is what happened versus some other path-breaking event.
