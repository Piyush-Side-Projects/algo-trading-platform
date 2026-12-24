"""The Multibagger list: fast-growing companies picked on their results and held for the long run.

book.py     what is stored: the list, each company's figures, price check and news
figures.py  a company's results from Upstox, turned into pass / fail checks
screen.py   the search through every NSE company, once after each results season
news.py     exchange filings of listed and held stocks, sorted into review now / good news / for the record
daily.py    the evening price check: is it time to buy, did it fall hard
hold.py     the slower sell rule for these stocks

It is separate from the live breakout rules (app/calls/breakout.py), which it never changes. All cut-offs are judgement, not
tested. Nothing here buys or sells: it only alerts.
"""
