"""The live setup: single companies whose profit is growing fast, bought once their price shows it, with the exit known before the buy.

profits.py  every NSE company's profit growth, from NSE's own daily files, and the news of the last sessions
company.py  the company checks (growth, cash, one-time gains, auditor, pledged shares, bad news), answered by the app
rules.py    which list a stock is on: Universe (the numbers pass), Radar (the company passes too), Opportunity (buy at the next open)
orders.py   how much to buy: places, themes, the half size of the first months, the pause after a fall of the account
exits.py    the plan of a trade and its sale
themes.py   what a company makes: a label, and the most stocks held of one theme

No list of stocks is fixed: a stock is on one because it passes tonight. Bonus and stock split notices are a small second part.
Trades of the earlier breakout rules keep their own plan (calls/breakout.py).

What was tested (month-end lists from April 2025 to 24 December 2026, 0.45% charges, 10 places, 40 random buying orders):
buying at once made 67% in the middle; waiting for company news, or for a price at most 5% over the 50-day average, 78% (70 to 88), in
both halves. The limits were chosen after seeing results of one short period, and the company checks could not be tested."""
