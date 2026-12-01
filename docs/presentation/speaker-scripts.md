# Stockfolio presentation: speaker scripts

Eight slides, two in a row per presenter, about 1.5 minutes each: roughly 6 minutes in total. Bold labels in [brackets] mark the beats; they are not read aloud. The same scripts are in the PowerPoint speaker notes.

| Slides | Presenter | Covers | Time |
|---|---|---|---|
| 1–2 | William Nguyen | Problem and users; how the app works, with an example | ~1.5 min |
| 3–4 | Amy Wong | Architecture; modules and internal APIs | ~1.5 min |
| 5–6 | Bryce Brewster | Suggestion strategy; Strategy-pattern design decision | ~1.5 min |
| 7–8 | Joshua Bemowski | Testing by acceptance-criteria category; results and limitations | ~1.5 min |

---

## William Nguyen: slides 1 and 2

### Slide 1 — What Did We Build and Why?

**[Problem]**
First-time investors hear three words constantly: return, risk, and diversification.

Most of them have never seen how those three trade off. They usually learn from a stock tip.

**[Customer]**
Our client is a financial-literacy organization.

Their user knows how much they want to invest, and how much up-and-down they can stomach. They don't know the vocabulary yet.

**[Goal]**
So the app teaches through one worked example, not a lecture.

You enter an amount, pick Conservative, Balanced, or Growth, and get four stocks with a reason for each.

No login, no trades, and no promised return.

### Slide 2 — How Does It Work?

**[Flow]**
Behind the form there are six steps.

Check the input: blank, negative, zero, or letters get a clear error.

Analyze 20 well-known stocks across nine sectors, using a year of adjusted prices from Yahoo Finance.

Pick four from at least three sectors, allocate 100% of the money, then explain and compare.

**[Example]**
Here is Balanced with $10,000: Johnson & Johnson, ExxonMobil, Apple, and Walmart. Four sectors, in percentages and dollars.

Last year that mix returned 33.77%, about $13,377.

If every stock fell 10%, you would lose $1,000 and keep $9,000.

**[Handoff]**
Amy will show you how it's built.

---

## Amy Wong: slides 3 and 4

### Slide 3 — How Is It Built?

**[Architecture]**
Stockfolio is a layered monolith: one Flask process that serves the pages and does the math.

**[Why]**
The workflow is short, there are no accounts, and the data fits in memory.

A separate service or a database would only add more ways to break.

**[The layers]**
The browser talks to the web layer, and that layer has no strategy logic.

It calls exactly one thing: PortfolioService, a facade that runs validate, analyze, score, allocate, compare.

Below it are four modules. At the bottom, the data layer reads a saved snapshot of prices.

So the site never calls Yahoo, or any AI service, while you are using it.

### Slide 4 — What Does Each Module Expose?

**[Internal APIs]**
Each module exposes just a few calls.

The service's suggest takes the amount and the profile and returns the whole portfolio.

Validation returns clean values, or one message per bad field.

Analytics computes historical return, final price minus initial price, divided by initial, plus volatility.

Strategies scores, selects, and weights the stocks.

Portfolio math turns weights into dollars, adds up the weighted return, and builds the comparisons and the 10% drop.

**[Bottom line]**
Each layer only talks to the one below it, so every module can be tested on its own.

Bryce will explain how the stocks get picked.

---

## Bryce Brewster: slides 5 and 6

### Slide 5 — How Does It Pick the Stocks?

**[The score]**
Every stock gets a return rank and a volatility rank, from zero to one.

Each profile has a target risk and a return appetite. The score rewards return and penalizes distance from the target.

**[Profiles]**
Conservative aims calm. Balanced aims for the middle. Growth aims volatile and cares most about return.

**[Rules]**
Positive returns go first. We add one new sector at a time until we have four, and every weight stays between 10 and 40 percent.

**[Result]**
Volatility climbs from 13.5 to 14.3 to 14.9 percent, and returns climb from 30.4 to 33.8 to 35.2.

We tuned that on this year's data, and the app says so.

### Slide 6 — What Was Our Key Design Decision?

**[Strategy pattern]**
We used the Strategy pattern.

One base class holds everything shared: scoring, the sector rule, and the explanations. Three small subclasses change only the weights and the wording.

**[Why]**
The service never asks, "Is this Growth?" Adding a fourth profile is one class and one config line, and each profile is tested on its own.

**[Trade-off]**
It costs a few more classes than a simple lookup table. We took that, because what is shared and what changes are easy to find.

**[Handoff]**
Joshua will show you how we tested it.

---

## Joshua Bemowski: slides 7 and 8

### Slide 7 — How Did We Test It?

**[Results]**
We have 604 automated tests, and all of them pass. They cover eight acceptance criteria in six categories.

**[Categories]**
Data: the app loads the saved snapshot and never calls Yahoo during a visit.

Input validation: 92 tests for bad amounts and missing profiles, each answered with a clear message, not a crash.

Calculations: checked against fake prices with answers we worked out by hand.

Portfolio rules: four stocks, at least three sectors, 100% allocated. Then the output, the comparisons, and the methodology page.

**[Spreadsheet check]**
We also rebuilt the $10,000 case in a spreadsheet. Coca-Cola goes from $71.23 to $97.40, plus 36.75%, and the app matches.

### Slide 8 — What Did We Learn, and Where Does It Stop?

**[Results]**
Conservative earned 30.4%, Balanced 33.8%, and Growth 35.2%. An even split of all 20 stocks earned 14.3%.

**[The honest part]**
Conservative did slightly worse than an even split of its own four stocks. It traded a little return for a smoother ride, and that is exactly the lesson we want a beginner to see.

And a 10% drop still costs $1,000, no matter how many sectors you hold.

**[Limits]**
One year of data, a hand-picked list of big companies, no fees or taxes, and testing on one snapshot and one browser.

**[Closing line]**
It is a teaching tool, not financial advice. Thank you. We are happy to take questions.
