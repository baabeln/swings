# Mathematics of Swings

This document derives every quantitative step Swings performs, from option
pricing through scanner filters and alert state. It assumes single-variable and
multivariable calculus, basic probability (normal distribution, expectation), and
no prior finance background. Each section names the source file and function so
the math can be checked against the implementation.

Swings is a research tool. Every formula below produces an *indicative
estimate*, not an executable price, forecast, or order instruction.

## Contents

1. [Notation and units](#1-notation-and-units)
2. [Does Swings use machine learning?](#2-does-swings-use-machine-learning)
3. [Time to expiry](#3-time-to-expiry)
4. [The pricing model: Black–Scholes–Merton](#4-the-pricing-model-blackscholesmerton)
5. [Put–call parity and price bounds](#5-putcall-parity-and-price-bounds)
6. [Implied volatility by root finding](#6-implied-volatility-by-root-finding)
7. [The Greeks](#7-the-greeks)
8. [Position values, returns and alert levels](#8-position-values-returns-and-alert-levels)
9. [Scenario projections](#9-scenario-projections)
10. [Quote quality gates](#10-quote-quality-gates)
11. [Scanner: the washout filter](#11-scanner-the-washout-filter)
12. [Scanner: 30-day constant-maturity IV](#12-scanner-30-day-constant-maturity-iv)
13. [Scanner: custom IV rank and percentile](#13-scanner-custom-iv-rank-and-percentile)
14. [Scanner: realized volatility](#14-scanner-realized-volatility)
15. [Scanner: volume shelves](#15-scanner-volume-shelves)
16. [Scanner: candidate selection and ranking](#16-scanner-candidate-selection-and-ranking)
17. [Alert state machine with hysteresis](#17-alert-state-machine-with-hysteresis)
18. [Mean-reversion signals](#18-mean-reversion-signals)
19. [Entry tickets](#19-entry-tickets)
20. [Vertical spreads and covered calls](#20-vertical-spreads-and-covered-calls)
21. [Trade journal](#21-trade-journal)
22. [Verification evidence](#22-verification-evidence)
23. [Model limitations](#23-model-limitations)
24. [References](#24-references)

## 1. Notation and units

| Symbol | Meaning | Units in code |
|---|---|---|
| $S$ | Underlying price (last trade) | dollars per share |
| $K$ | Strike price | dollars per share |
| $T$ | Time to expiry | years (ACT/365) |
| $\sigma$ | Volatility | annualized fraction, e.g. $0.32 = 32\%$ |
| $r$ | Risk-free rate, continuously compounded | annual fraction, default $0.042$ |
| $q$ | Dividend yield, continuously compounded | annual fraction, default $0$ |
| $C, P$ | Call and put value | dollars per share |
| $N(x)$ | Standard normal CDF | $N(x)=\int_{-\infty}^{x}\varphi(u)\,du$ |
| $\varphi(x)$ | Standard normal density | $\varphi(x)=\frac{1}{\sqrt{2\pi}}e^{-x^2/2}$ |
| $m$ | Contract multiplier | always $100$ shares |
| $n$ | Contracts held | integer |
| $c_0$ | Entered cost | dollars per share |

Option prices are always quoted *per share*. One contract is worth $m=100$ times
the per-share figure.

## 2. Does Swings use machine learning?

**No.** No component of Swings is trained, and no parameter is learned from
labeled data. This was checked by searching the source for model-training
libraries, fitting routines and training loops; none exist. The only numerical
library calls are SciPy's normal CDF (`scipy.special.ndtr`), SciPy's Brent root
finder (`scipy.optimize.brentq`), and NumPy statistics and histograms.

Two things can look like learning but are not:

* **Implied volatility is calibration, not training.** For each option, Swings
  solves one equation, $C_{\text{model}}(\sigma)=C_{\text{market}}$, for one
  unknown (Section 6). There is no dataset, loss function averaged over
  examples, or generalization to unseen data. The answer is a deterministic
  function of today's quote.
* **Strategy thresholds are fixed settings, not fitted values.** The washout
  threshold ($-7\%$), IV-rank threshold ($80$), DTE band ($30$–$45$ days), delta
  band ($0.58$–$0.68$), and spread limit ($5\%$) are defaults in
  `src/swings/models.py` (`Strategy`). They were not optimized on historical
  returns, and the app makes no profitability claim.

### What training an ML component would require

If a learned component were added later, for example a model predicting the
probability that a scanner candidate reaches its $+15\%$ target, the research
literature points to specific requirements:

* **There is evidence that learning can work here.** Hutchinson, Lo and Poggio
  (1994) trained neural networks on option prices and recovered Black–Scholes-like
  pricing and hedging behaviour from data alone. This supports learned models
  as a complement to closed-form pricing, not a replacement.
* **Backtest overfitting is the dominant risk.** Bailey, Borwein, López de Prado
  and Zhu (2014) show that trying many strategy variants on one history
  inflates apparent performance, and that the best in-sample variant often
  fails out of sample. Any threshold search over the
  `Strategy` fields would be exactly this kind of multiple testing.
* **Data must be point-in-time.** Swings deliberately refuses to fabricate IV
  history (Section 13). A trained model would need the same discipline. Training
  labels must use only information available at the decision timestamp, and
  validation must be walk-forward (train on earlier dates, test on later dates),
  never a random shuffle of dates.
* **The current history is too short.** IV rank needs six calendar months of
  daily captures before it reports anything. A supervised model would need many
  independent washout episodes, which accumulate far more slowly than daily
  observations.

Until those conditions hold, the transparent rule-based design below is the
evidence-appropriate choice: every filter is explainable and auditable.

## 3. Time to expiry

**Code:** `pricing.years_remaining`, `calendar.Exchange.option_close`.

Swings measures time in actual elapsed seconds to a verified, timezone-aware
expiry cutoff $t_{\text{exp}}$, converted with the ACT/365 convention:

$$
T = \max\!\left(0,\ \frac{t_{\text{exp}} - t_{\text{now}}}{365 \times 24 \times 3600\ \text{s}}\right).
$$

The cutoff is the option's last regular-session close on the expiry date. For
example, `2027-01-15T21:15:00+00:00` (4:15 PM Eastern) appears in the MSFT card
because designated ETFs and some stocks trade options until 4:15 PM. Using
seconds rather than whole days keeps $T$ continuous. Theta (Section 7) is then
a true derivative instead of a step function.

Calendar **days to expiry** (DTE), used by the scanner band and the DTE
reminder, is a separate integer:

$$
\text{DTE} = (\text{expiry date}) - (\text{today's date in New York}),\quad \text{in calendar days}.
$$

## 4. The pricing model: Black–Scholes–Merton

**Code:** `pricing.price`, constant `MODEL`.

### 4.1 Assumption: geometric Brownian motion

The model assumes the stock price follows

$$
dS_t = (r - q) S_t\,dt + \sigma S_t\,dW_t
$$

under the *risk-neutral* probability measure, where $W_t$ is a standard Brownian
motion. Black and Scholes (1973) and Merton (1973) showed that a continuously
rebalanced portfolio of stock and bond can replicate the option exactly. As a
result, the option's fair value cannot depend on investors' expected return,
only on $r$. That is why the drift is $r-q$: the stock earns the risk-free rate
in total, $q$ of it paid out as dividends.

### 4.2 Solving the stochastic differential equation

Apply Itô's lemma to $f(S)=\ln S$, using $f'(S)=1/S$ and $f''(S)=-1/S^2$:

$$
d(\ln S_t) = \frac{1}{S_t}dS_t - \frac{1}{2}\frac{1}{S_t^2}(dS_t)^2
= \left(r - q - \tfrac{1}{2}\sigma^2\right)dt + \sigma\,dW_t,
$$

since $(dS_t)^2=\sigma^2S_t^2\,dt$. The right side has constant coefficients,
so integrating from $0$ to $T$ gives

$$
\ln S_T = \ln S_0 + \left(r - q - \tfrac{1}{2}\sigma^2\right)T + \sigma\sqrt{T}\,Z,\qquad Z\sim\mathcal N(0,1).
$$

So $\ln S_T$ is normal. The $-\tfrac12\sigma^2$ term (the *Itô correction*)
ensures $\mathbb E[S_T]=S_0e^{(r-q)T}$, because
$\mathbb E[e^{\sigma\sqrt T Z}]=e^{\sigma^2T/2}$.

### 4.3 Pricing as a discounted expectation

The call pays $\max(S_T-K,0)$ at expiry. Its value today is the risk-neutral
expectation discounted at $r$:

$$
C = e^{-rT}\,\mathbb E\big[(S_T-K)^+\big]
= e^{-rT}\int_{-\infty}^{\infty}\big(S_T(z)-K\big)^+\varphi(z)\,dz.
$$

The payoff is positive when $S_T(z)>K$, which means

$$
z > -d_2,\qquad d_2 = \frac{\ln(S/K) + (r - q - \tfrac12\sigma^2)T}{\sigma\sqrt T}.
$$

Split the integral into two terms.

**Strike term.** Using the symmetry of $\varphi$,

$$
e^{-rT}K\int_{-d_2}^{\infty}\varphi(z)\,dz = Ke^{-rT}N(d_2).
$$

**Stock term.** Write
$S_T(z) = S e^{(r-q)T}\,e^{-\sigma^2T/2+\sigma\sqrt T z}$ and complete the
square in the exponent:

$$
-\tfrac{1}{2}z^2 + \sigma\sqrt T z - \tfrac{1}{2}\sigma^2T = -\tfrac{1}{2}\big(z-\sigma\sqrt T\big)^2.
$$

Substitute $u=z-\sigma\sqrt T$. The lower limit becomes
$-d_2-\sigma\sqrt T=-d_1$, so

$$
e^{-rT}\,Se^{(r-q)T}\int_{-d_1}^{\infty}\varphi(u)\,du = Se^{-qT}N(d_1),
\qquad d_1 = d_2 + \sigma\sqrt T.
$$

Combining the two terms:

$$
\boxed{C = Se^{-qT}N(d_1) - Ke^{-rT}N(d_2)}
$$

$$
d_1 = \frac{\ln(S/K) + (r-q)T}{\sigma\sqrt T} + \frac{\sigma\sqrt T}{2},
\qquad d_2 = d_1 - \sigma\sqrt T.
$$

The code writes this exactly: `width` $=\sigma\sqrt T$,
`d1 = (log(S) - log(K) + (r - q) T) / width + width / 2`.

The same calculation for the put payoff $(K-S_T)^+$ gives

$$
\boxed{P = Ke^{-rT}N(-d_2) - Se^{-qT}N(-d_1)}
$$

The code unifies both with $\text{sign}=+1$ for calls and $-1$ for puts:

$$
V = \max\!\Big(0,\ \text{sign}\cdot\big[Se^{-qT}N(\text{sign}\cdot d_1) - Ke^{-rT}N(\text{sign}\cdot d_2)\big]\Big).
$$

The outer $\max(0,\cdot)$ only removes tiny negative floating-point round-off.

### 4.4 Interpretation of $N(d_1)$ and $N(d_2)$

* $N(d_2)$ is the risk-neutral probability that the call finishes in the money,
  $\Pr(S_T>K)$.
* $Se^{-qT}N(d_1)$ is the present value of receiving the stock *in the states
  where* it finishes above $K$. Here $N(d_1)$ is that same probability measured
  under the stock-numeraire measure.

### 4.5 Degenerate cases

When $T=0$ or $\sigma=0$, $S_T$ is deterministic. The code then returns the
discounted intrinsic value $\max\big(0,\ \text{sign}(Se^{-qT}-Ke^{-rT})\big)$,
which is the $\sigma\to0$ limit of the formula. When $T=0$, this is ordinary
intrinsic value.

### 4.6 Why a European model for American options?

US equity options are American (exercisable early); the formula prices European
options (exercisable only at expiry). For a **call with no dividends**
($q=0$, the Swings default), Merton (1973) proved that early exercise is never
optimal. The American and European call values are then identical, and the
approximation is exact in that case. With dividends, and for puts, American
values exceed European values. Barone-Adesi and Whaley (1987) quantify the
early-exercise premium. Swings labels every output "European BSM approximation
for American equity/ETF options" for this reason.

## 5. Put–call parity and price bounds

**Code:** bounds in `pricing.implied_volatility`.

Subtracting the boxed put formula from the call formula and using
$N(x)+N(-x)=1$ gives **put–call parity**:

$$
C - P = Se^{-qT} - Ke^{-rT}.
$$

Bounds that any finite volatility must respect follow from the price limits:

* As $\sigma\to0^+$: $d_1,d_2\to\pm\infty$ together, so $C\to(Se^{-qT}-Ke^{-rT})^+$.
* As $\sigma\to\infty$: $d_1\to+\infty$ and $d_2\to-\infty$, so $C\to Se^{-qT}$.

Hence, for calls,

$$
\max\!\big(0,\ Se^{-qT}-Ke^{-rT}\big) < C < Se^{-qT},
$$

and for puts,

$$
\max\!\big(0,\ Ke^{-rT}-Se^{-qT}\big) < P < Ke^{-rT}.
$$

A market midpoint outside these open intervals has *no* finite positive implied
volatility. Swings reports "premium outside strictly positive finite-IV
discounted bounds" instead of inventing one.

## 6. Implied volatility by root finding

**Code:** `pricing.implied_volatility`.

Implied volatility (IV) is the $\sigma$ that makes the model price match the
observed option midpoint $M=(\text{bid}+\text{ask})/2$:

$$
g(\sigma) = V(\sigma) - M = 0.
$$

### 6.1 Existence and uniqueness

Vega (Section 7.4) is $\partial V/\partial\sigma = Se^{-qT}\varphi(d_1)\sqrt T>0$
for every $T>0$. So $V(\sigma)$ is strictly increasing and continuous. By the
limits in Section 5, it maps $(0,\infty)$ onto exactly the open bound interval.
By the intermediate value theorem, any $M$ strictly inside the bounds has
exactly one root $\sigma^*$.

### 6.2 Brent's method

Swings brackets the root on $[10^{-8},\ 10]$ (that is, $0.000001\%$ to $1000\%$).
It first checks that $g(10^{-8})\le0\le g(10)$, then calls Brent's method
(Brent 1973) with absolute tolerance $10^{-12}$.

Brent's method combines three steps:

* **Bisection** halves the bracket each step. It is guaranteed to converge,
  with error $\le (b-a)/2^k$ after $k$ steps.
* **Secant steps** use the line through the last two points; they converge
  superlinearly near a smooth root.
* **Inverse quadratic interpolation** fits $\sigma$ as a quadratic in $g$ through
  three points and evaluates it at $g=0$.

At every iteration, Brent keeps a sign-changing bracket and falls back to
bisection whenever an interpolation step would leave the bracket or shrink it
too slowly. This gives bisection's guarantee with near-secant speed. Newton's
method is avoided because vega $\to0$ for deep in- or out-of-the-money options,
and dividing by a tiny vega can overshoot to negative volatility.

### 6.3 Why the midpoint

The bid is what you could sell for, and the ask is what you could buy for. The
midpoint is the standard unbiased point estimate of fair value inside the spread.
Swings computes it only when $\text{bid}>0$ and $\text{ask}\ge\text{bid}$; otherwise
the quote is treated as missing or crossed.

## 7. The Greeks

**Code:** `pricing.greeks`.

The Greeks are partial derivatives of the option value. They describe how the
price responds to small changes in each input.

### 7.1 A key identity

Most simplifications rest on

$$
Se^{-qT}\varphi(d_1) = Ke^{-rT}\varphi(d_2).
$$

**Proof.** Using $d_2=d_1-\sigma\sqrt T$,

$$
\frac{\varphi(d_2)}{\varphi(d_1)} = e^{(d_1^2-d_2^2)/2} = e^{\sigma\sqrt T\,(d_1+d_2)/2}.
$$

Since $(d_1+d_2)/2 = \big(\ln(S/K)+(r-q)T\big)/(\sigma\sqrt T)$, the exponent
equals $\ln(S/K)+(r-q)T$. Hence $\varphi(d_2)=\varphi(d_1)\,\frac{S}{K}e^{(r-q)T}$.
Multiply both sides by $Ke^{-rT}$. $\blacksquare$

Also note $\partial d_1/\partial S=\partial d_2/\partial S = 1/(S\sigma\sqrt T)$.

### 7.2 Delta $\Delta=\partial V/\partial S$

Differentiate the call formula with the product and chain rules:

$$
\frac{\partial C}{\partial S} = e^{-qT}N(d_1) + \underbrace{Se^{-qT}\varphi(d_1)\frac{\partial d_1}{\partial S} - Ke^{-rT}\varphi(d_2)\frac{\partial d_2}{\partial S}}_{=0\ \text{by the identity}}.
$$

$$
\boxed{\Delta_{\text{call}} = e^{-qT}N(d_1),\qquad \Delta_{\text{put}} = -e^{-qT}N(-d_1)}
$$

The code computes `sign * discount * ndtr(sign * d1)` with `discount` $=e^{-qT}$.
Delta is the dollar change in the per-share option price for a $\$1$ move in the
stock. It is also the share-equivalent hedge ratio. A delta of $0.62$ behaves
like $62$ shares per contract for small moves.

### 7.3 Gamma $\Gamma=\partial^2V/\partial S^2$

$$
\Gamma = \frac{\partial}{\partial S}\big(e^{-qT}N(d_1)\big) = e^{-qT}\varphi(d_1)\frac{1}{S\sigma\sqrt T}.
$$

It is the same for calls and puts, because parity makes $C-P$ linear in $S$.
The code uses `discount * density / (spot * width)`.

### 7.4 Vega $\nu=\partial V/\partial\sigma$

Here $\partial d_1/\partial\sigma = -d_2/\sigma$ and $\partial d_2/\partial\sigma=-d_1/\sigma$.
After applying the identity, all terms cancel except

$$
\nu = Se^{-qT}\varphi(d_1)\sqrt T.
$$

Swings reports **vega per volatility point**, i.e. per $0.01$ change in
$\sigma$: $\nu/100$. A vega of $\$0.67$ means IV rising from $31.85\%$ to $32.85\%$
adds about $\$0.67$ per share.

### 7.5 Theta $\Theta$

Theta is the change in value as time passes. Calendar time moving forward
*reduces* $T$, so $\Theta=-\partial V/\partial T$. Differentiating the call
formula with respect to $T$, again using the identity to merge the density
terms:

$$
\Theta_{\text{call}} = -\frac{Se^{-qT}\varphi(d_1)\,\sigma}{2\sqrt T} - rKe^{-rT}N(d_2) + qSe^{-qT}N(d_1).
$$

The put version flips the signs of the last two terms and the arguments of $N$.
The code covers both with `sign`:

$$
\Theta = -\frac{Se^{-qT}\varphi(d_1)\sigma}{2\sqrt T} - \text{sign}\cdot rKe^{-rT}N(\text{sign}\,d_2) + \text{sign}\cdot qSe^{-qT}N(\text{sign}\,d_1).
$$

Swings reports **theta per calendar day**, $\Theta/365$, consistent with ACT/365
time. The first term is time decay of optionality. It grows like $1/\sqrt T$,
which is why decay accelerates near expiry, and why there is a 14-day DTE
reminder.

### 7.6 Local versus provider Greeks

Swings computes the Greeks above from its own IV, $r$ and $q$ ("Local"). It also
displays Tradier's ORATS-sourced Greeks as an independent comparison, never as
inputs. Small differences, such as delta $0.499$ versus $0.506$ in the MSFT
example, come from different rate, dividend and volatility-surface choices.

## 8. Position values, returns and alert levels

**Code:** `work.Work.analyze`, `pricing.position_levels`, dashboard template.

With entered cost $c_0$, observed bid $b$, $n$ contracts and multiplier $m=100$:

| Quantity | Formula | MSFT example |
|---|---|---|
| Cost basis | $c_0\,m\,n$ | $30.78\times300=\$9{,}234.00$ |
| Contract value (bid side) | $b\,m$ | $19.55\times100=\$1{,}955.00$ |
| Position value | $b\,m\,n$ | $\$5{,}865.00$ |
| Unrealized P/L (bid side) | $(b-c_0)\,m\,n$ | $-\$3{,}369.00$ |
| Return on cost | $b/c_0-1$ | $-36.48\%$ |

The **bid** is used, not the midpoint, because selling a long option receives the
bid. This is the conservative liquidation estimate.

Alert levels are fixed fractions of the entered cost, never of the current price:

$$
L_1 = c_0(1+p_1),\qquad L_2 = c_0(1+p_2),\qquad F = c_0(1-\ell),
$$

with defaults $p_1=0.15$, $p_2=0.25$, $\ell=0.20$. For $c_0=30.78$:
$L_1=35.397$, $L_2=38.475$, $F=24.624$. These match the dashboard.

## 9. Scenario projections

**Code:** `pricing.scenarios`, `calendar.Exchange.projection`.

Each scenario reprices the option at a future date $t_h$ under assumed changes.
The default horizon is five calendar days; five trading sessions is optional.

1. **Horizon:** $T_h = \max\big(0,\ (t_{\text{exp}}-t_h)/\text{year}\big)$.
2. **Volatility:** the IV falls four points, $\sigma_h=\max(\sigma_{\text{floor}},\ \sigma-0.04)$,
   with $\sigma_{\text{floor}}=\min(10^{-6},\sigma)$. This models IV
   contraction after a washout. The floor only prevents a nonpositive
   volatility. The table shows "floor binding" when it applies.
3. **Spot levels:** steady $S_h=S$; bounce $S_h=1.05S$; and, optionally, a
   supplied or detected volume shelf (Section 15).
4. **Premium:** $V_h = V_{\text{BSM}}(S_h, K, T_h, \sigma_h, r, q)$.
5. **Cost-based return:** $V_h/c_0-1$.

In the MSFT example, steady shows $\$15.88$ and $-48.40\%$. Holding the price
flat for five days loses both time value (theta) and four volatility points
(about $4\times$ vega), which is the cost of owning optionality while IV mean-reverts.

These are deterministic "what-if" evaluations, not probability-weighted
forecasts and not sale prices.

## 10. Quote quality gates

**Code:** `calendar.quote_gate`.

Before any quote feeds pricing or alerts, Swings checks that it is usable.
With $\tau_i$ the bid, ask, trade and receipt timestamps of both the underlying
and the option:

* **Identity:** the option belongs to the underlying, is a standard contract,
  and both quotes come from the same environment.
* **Sides:** both midpoints exist (positive bid, ask $\ge$ bid).
* **Trades:** both last trade prices are positive.
* **Freshness:** for every $\tau_i$, $-5\,\text{s} \le t_{\text{now}}-\tau_i \le 120\,\text{s}$.
  The negative tolerance absorbs small clock differences.
* **Synchronization:** $\max_i\tau_i-\min_i\tau_i\le60\,\text{s}$, so that the
  stock and option prices describe the same moment. Pricing a stale option
  against a fresh stock price would distort the implied volatility.

A scan stays valid for $120$ s after its oldest candidate timestamp.

## 11. Scanner: the washout filter

**Code:** `scanner.screen`.

A *washout* is a sharp, short-term drop. Let $\bar S_{-2}$ be the closing price
two completed sessions before today. The drawdown is

$$
D = \frac{S}{\bar S_{-2}} - 1,
$$

and the filter passes when $D\le w$, with default $w=-7\%$ (a tolerance of
$10^{-12}$ absorbs floating-point error). For NVDA in the reported scan,
$D=+4.07\%$ against the 2026-11-27 close, so it failed.

This is a simple return over two sessions. It does not use log returns,
because the threshold is stated in ordinary percentage terms.

## 12. Scanner: 30-day constant-maturity IV

**Code:** `scanner.constant_maturity`, `work.Work.scan_symbol`.

IV differs by expiry, and listed expiries move closer every day. To compare IV
across days, Swings computes the IV of a hypothetical option with exactly
$30$ calendar days ($\tau^*=30\times86400$ s) to expiry.

1. For every valid call (Section 10), solve for its IV (Section 6).
2. For each expiry, keep the **at-the-money** call: the strike nearest $S$,
   ties broken by contract symbol.
3. Pick the nearest expiries on each side of 30 days, $\tau_1<\tau^*<\tau_2$,
   with ATM volatilities $\sigma_1,\sigma_2$.
4. Interpolate **total variance** $\sigma^2\tau$ linearly in time:

$$
w = \frac{\tau^*-\tau_1}{\tau_2-\tau_1},\qquad
\sigma_{30}^2\,\tau^* = (1-w)\,\sigma_1^2\tau_1 + w\,\sigma_2^2\tau_2,
\qquad
\sigma_{30} = \sqrt{\frac{(1-w)\sigma_1^2\tau_1 + w\sigma_2^2\tau_2}{\tau^*}}.
$$

**Why variance, not volatility?** Under the model in Section 4,
$\operatorname{Var}(\ln S_T)=\sigma^2T$. Variances of independent increments
add over time; volatilities do not. Interpolating $\sigma^2\tau$ is therefore the
calendar-consistent choice. It is also how the Cboe VIX methodology produces its
constant 30-day measure (Cboe 2019). If an expiry is exactly 30 days, its IV is
used directly. If no expiries bracket 30 days, Swings does not extrapolate; it
reports "no valid maturities bracketing 30 calendar days".

**Example:** $\sigma_1=30\%$ at 24 days and $\sigma_2=36\%$ at 38 days give
$w=6/14$ and $\sigma_{30}=33.39\%$, slightly above the simple average of $33\%$.
The longer tenor carries more variance per unit of weight.

At most one point per symbol, method and session is saved. It is saved only
during the final 15 minutes of a verified production session, so every point is
comparable.

## 13. Scanner: custom IV rank and percentile

**Code:** `scanner.iv_context`.

Given today's $\sigma_{30}=x$ and the saved prior daily values
$v_1,\dots,v_n$ in the last six calendar months:

$$
\text{IV rank} = 100\cdot\frac{x-\min(x,v_1,\dots,v_n)}{\max(x,v_1,\dots,v_n)-\min(x,v_1,\dots,v_n)},
\qquad
\text{IV percentile} = 100\cdot\frac{\#\{i: v_i<x\}}{n}.
$$

* **Rank** places today within the observed *range*, from 0 at the low to 100
  at the high. One extreme day can stretch the range.
* **Percentile** counts the share of *days* below today and is robust to single
  outliers.

The filter uses rank $\ge 80$, which means IV is near the top of its recent
range, so options are expensive relative to recent history. This matches the
washout premise: fear inflates IV, and the scenarios assume it later contracts.

**Coverage requirements.** Every condition must hold, or rank is "unavailable"
rather than estimated:

1. Six calendar months have elapsed since the first saved capture ("warming up").
2. The first expected session in the window has an observation.
3. $n\ge100$ and $n/n_{\text{expected}}\ge0.9$, where $n_{\text{expected}}$ is
   the number of exchange sessions in the window.

If the range is zero ($\max=\min$), rank is undefined, since the formula would
divide by zero, and is reported as unavailable.

This is deliberately *not* the 52-week IV rank that brokerages show. Swings
uses only data it captured itself with one fixed method, so it never mixes
inconsistent sources and never backfills history.

## 14. Scanner: realized volatility

**Code:** `scanner.realized_volatility`.

Realized volatility measures how much the stock actually moved. Using the last
$W+1$ completed closes ($W\in\{20,60\}$), compute log returns

$$
r_i = \ln\frac{P_i}{P_{i-1}},\qquad i=1,\dots,W,
$$

their sample standard deviation with Bessel's correction,

$$
s = \sqrt{\frac{1}{W-1}\sum_{i=1}^{W}(r_i-\bar r)^2},
$$

and annualize:

$$
\sigma_{\text{RV}} = s\sqrt{252}.
$$

**Why $\sqrt{252}$?** If daily log returns are independent with variance $s^2$,
the variance over $252$ trading days (one year) is $252\,s^2$, so the standard
deviation scales by $\sqrt{252}$. Log returns are used because they add across
days: $\ln(P_W/P_0)=\sum r_i$. This matches the model's $\ln S_T$ in Section 4.2.
Comparing $\sigma_{\text{RV}}$ with IV shows whether options price more movement
than the stock has recently delivered.

History is rejected, not repaired, when bars are duplicated, missing sessions,
internally inconsistent ($\text{low}\le\text{close}\le\text{high}$ violated), or
flagged for a corporate-action adjustment problem.

## 15. Scanner: volume shelves

**Code:** `scanner.volume_shelves`.

A *shelf* is a price level where heavy trading previously occurred. Such levels
often act as resistance on a rebound and are a natural target for the scenario
in Section 9.

1. Over the last 60 completed sessions, compute each day's typical price
   $\tilde P_j = (H_j+L_j+C_j)/3$.
2. Build a histogram of $\tilde P_j$ with $40$ equal-width bins between the
   minimum and maximum, weighting each day by its volume $V_j$. The bin weight
   is $B_k=\sum_{j:\tilde P_j\in\text{bin }k}V_j$.
3. A bin center $c_k$ is a candidate when it is a local peak
   ($B_k>B_{k-1}$ and $B_k\ge B_{k+1}$), is positive, and lies $8\%$–$15\%$ above
   the current price: $1.08S\le c_k\le1.15S$.
4. Report up to three candidates, ordered by weight (heaviest first).

This approximates a true volume-at-price profile. Daily bars assign the whole
day's volume to one price, so the result is labelled "approximate". In the NVDA
scan, the shelves at $\$176.32$ and $\$170.86$ were the two heaviest peaks in that
band.

## 16. Scanner: candidate selection and ranking

**Code:** `scanner.candidate_calls`.

Each listed option is checked in two stages. In the first stage, a missing
expiry or strike outranks a missing underlying trade, which outranks a put; any
of these replaces a quote-quality failure as the reported reason. That is why
every put shows "only standard calls are scanner candidates" even when its quote
is also stale. In the second stage, the first failing check is reported:

1. Identity and quote quality: metadata, underlying trade, calls only, then
   the quote gates of Section 10.
2. $\text{DTE}\in[30,45]$.
3. Expiry cutoff metadata is available for the symbol.
4. **Relative spread** $\dfrac{\text{ask}-\text{bid}}{M} < 5\%$. Crossing a wide
   spread loses value immediately: buying at the ask and selling at the bid costs
   the full relative spread.
5. An IV solution exists at the midpoint (Section 6).
6. **Local delta** $\Delta\in[0.58,0.68]$. Delta in this band selects
   moderately in-the-money calls. They have more intrinsic value and less pure
   time value than at-the-money calls, while still giving leverage.

Survivors are sorted by the tuple

$$
\big(|\Delta-0.62|,\ \text{relative spread},\ \text{contract symbol}\big)
$$

(closest to the preferred delta first, then tightest spread, then a
deterministic tie-break), and the top $10$ are kept.

**Suggested prices.** For a verified minimum price increment $h$:

$$
\text{entry} = h\cdot\operatorname{round}_{\text{half-up}}(M/h),\qquad
\text{target}_{15} = h\cdot\big\lceil 1.15M/h\big\rceil,\qquad
\text{target}_{25} = h\cdot\big\lceil 1.25M/h\big\rceil.
$$

Targets round *up* so that a rounded target never falls short of the intended
gain. Decimal arithmetic avoids binary floating-point errors such as
$0.1+0.2\ne0.3$. Without a verified increment, the raw values are shown and
labelled "not order-ready".

**Eligibility** additionally requires every filter to pass: washout, IV rank
$\ge80$, earnings, and a verified production session. The earnings filter
excludes symbols with an earnings event within the next $7$ calendar days, or with
unknown or stale earnings information. Earnings announcements cause volatility
jumps that the constant-$\sigma$ model of Section 4 does not represent.

## 17. Alert state machine with hysteresis

**Code:** `monitor._transition`, `monitor.evaluate_position`.

A naive rule "alert when bid $\ge L$" would fire repeatedly while the bid hovers
around $L$. Swings instead tracks one *armed* flag per rule and fires only on a
transition from armed to triggered.

With hysteresis band $h=0.02$ (2% of entry cost) and bid $b$:

| Rule | Fires when armed and | Re-arms when |
|---|---|---|
| Profit target $L_1$, $L_2$ | $b\ge L$ | $b\le L-hc_0$ |
| Premium floor $F$ | $b\le F$ | $b\ge F+hc_0$ |
| Underlying stop $X$ | $S\le X$ | $S\ge X(1+h)$ |
| DTE reminder $D$ | $0\le\text{DTE}\le D$ | never (once per rule version) |

Formally, with state $a_t\in\{\text{armed},\text{disarmed}\}$:

$$
a_{t+1} =
\begin{cases}
\text{disarmed} & a_t=\text{armed}\ \land\ \text{condition}_t \quad(\text{emit event})\\
\text{armed} & a_t=\text{disarmed}\ \land\ \text{recovered}_t\\
a_t & \text{otherwise.}
\end{cases}
$$

Between the trigger and re-arm thresholds lies a dead band of width $hc_0$, about
$\$0.62$ per share for MSFT. Noise smaller than this cannot produce a second
alert. This is the same principle as a thermostat's on/off gap (a Schmitt
trigger). The first evaluation starts armed, so an already-true condition fires
once, labelled "current condition" instead of "crossing". Events expire after
$30$ minutes ($24$ hours for DTE reminders), so stale prices are never
delivered late.

## 18. Mean-reversion signals

**Code:** `signals.py` (pure functions), combined by `scanner.mean_reversion` and
`scanner.screen`.

Every function returns a value *or* an explicit reason; a missing input never
becomes zero.

**Daily volatility.** With completed closes $C_0,\dots,C_n$ and log returns
$r_j=\ln(C_j/C_{j-1})$, $\sigma_d$ is the sample standard deviation of the last
20 returns (`daily_volatility`).

**SMA z-score.** The dimensionless stretch below the 20-session mean, in daily
sigmas (`sma_zscore`):

$$Z=\frac{S-\mathrm{SMA}_{20}}{\sigma_d\,S}.$$

**Volatility-scaled washout.** Two sessions of independent returns have standard
deviation $\sqrt2\,\sigma_d$, so the alternative threshold is
(`sigma_washout_threshold`)

$$R_{2d}\le -m\sqrt2\,\sigma_d,\qquad m=\texttt{Strategy.washout\_sigma}=1.5.$$

The washout filter (Section 11) passes on *either* the fixed
$R_{2d}\le\texttt{Strategy.washout}$ or this scaled threshold. Setting
`washout_sigma` to none disables the alternative; a disabled or unavailable
alternative never passes on its own.

**Ornstein–Uhlenbeck half-life.** Let $x_t=C_t-\mathrm{SMA}_{20}(t)$. Over the
latest 60 deviations, fit $\Delta x_t=-\kappa\,x_{t-1}+\varepsilon_t$ by least squares
through the origin:

$$\hat\kappa=-\frac{\sum x_{t-1}\Delta x_t}{\sum x_{t-1}^2},\qquad
t_{1/2}=\frac{\ln 2}{\hat\kappa}\ \text{sessions}.$$

$\hat\kappa\le0$ (no reversion) is reported as unavailable. The half-life is
informational: it is shown with a flag $t_{1/2}\le\texttt{max\_half\_life}=8$ but
does not gate eligibility.

**Volume profile.** Over the last 60 sessions, typical price
$\tilde P_j=(H_j+L_j+C_j)/3$ is histogrammed into 35 equal-width bins weighted
by volume (`volume_profile`). The point of control (POC) is the heaviest bin's
center. The high-volume node (HVN) target is the *nearest* bin center
$c_k\ge1.05\,S$ that is a local peak with at least mean weight. This differs from
the 8–15% scenario shelves of Section 15 and is likewise approximate.

**Flush low and technical stop.** `flush_low` is the lowest low of the last three
completed sessions, and the suggested underlying invalidation is
$\mathrm{round}(0.99\cdot\text{flush low},2)$.

**IV dislocation.** $\mathrm{IV}_{30}-\mathrm{RV}_{20}$ using the comparable 30-day
ATM IV (Section 12) and 20-session realized volatility (Section 14). The IV
filter passes on the custom rank (Section 13) *or* on
$\mathrm{IV}_{30}-\mathrm{RV}_{20}\ge\texttt{Strategy.iv\_premium}=0.10$, so it
can pass before six-month rank coverage has warmed up.

**Term structure.** `tenor_iv` picks, for the expiry nearest a target tenor
(14 and 45 calendar days, within half the tenor), the IV of the strike nearest
spot. Backwardation means $\mathrm{IV}_{14}>\mathrm{IV}_{45}$. It is displayed
only as a boost indicator; it is not a filter.

## 19. Entry tickets

**Code:** `work.MarketWork.create_ticket`, `state.insert_ticket`,
`monitor.enqueue_ticket`.

A scan whose filters all pass with at least one candidate persists one
`ENTRY_READY` ticket. The ticket is a frozen snapshot of spot, drawdown,
signals, POC/HVN shelf, technical stop, top candidate and alternatives,
IV/RV/term structure, local Greeks and the three Section 9 scenarios, with the
shelf at the HVN. The ticket and its single `entry_ready` outbox alert are
written in one transaction. No ticket is created while the symbol is held or
already has an unexpired ticket. Tickets expire at that day's option close,
and an expired, filled or dismissed ticket's alert is cancelled before sending.

Logging a fill atomically creates the monitored position at the *actual* entry
price and marks the ticket `FILLED`. Every exit level is recomputed from that
price, never from the signal midpoint.

## 20. Vertical spreads and covered calls

**Code:** `models.VerticalSpread`, `models.CoveredCall`, `pricing.spread_greeks`,
`pricing.spread_scenarios`, `pricing.credit_levels`, `monitor._price_rules`.

Only bullish verticals are modelled, with long strike $K_L$ below short
strike $K_S$ and width $W=K_S-K_L$:

* **Bull call debit spread:** pay $D$ with $0<D<W$. Max profit $W-D$, max loss
  $D$ per share.
* **Bull put credit spread:** collect $C$ with $0<C<W$. Max profit $C$, max loss
  $W-C$ per share.

**Net Greeks** are long minus short, per share:
$\Delta=\Delta_L-\Delta_S$, and likewise for $\Gamma$, $\Theta$ and $\nu$. For
a bull put spread, the short put is nearer the money, so $\Delta>0$, $\Theta>0$
and $\nu<0$ (tested). For a covered call, the shares contribute $\Delta=1$ per
share, so the net is $1-\Delta_{\text{call}}$.

**Scenarios** reprice both legs with the Section 9 model, each at its own IV, and
report the net value $V_L-V_S$.

**Executable values** never use midpoints. Both legs must pass the Section 10
gates:

* **Debit spread value to sell:** $\text{bid}_L-\text{ask}_S$. The premium
  targets and stop of Section 8 apply to this value.
* **Credit spread debit to close:** $X=\text{ask}_S-\text{bid}_L$.
* **Covered call debit to close:** $X=\text{ask}_{\text{call}}$.

**Credit rules** (`credit_levels`) for a credit $C$:

* `profit_first` fires when $X\le0.50\,C$.
* `profit_second` fires when $X\le0.25\,C$.
* The loss review fires when $X\ge(1+\ell)\,C$, with $\ell=1$ by default.

Profit alerts re-arm only after $X$ rises above the level plus
$C\cdot\text{hysteresis}$. For a covered call, `roll` also fires when
$S\ge0.99\,K_S$ and re-arms below that level times $(1-\text{hysteresis})$.
The DTE reminder and underlying technical stop apply to every structure.

## 21. Trade journal

**Code:** `journal.realized`, `journal.summarize`.

For a logged exit price $E$ against basis $B$, $n$ contracts and multiplier
$m=100$:

* **Debit** (long option or debit spread): per-share P/L is $E-B$.
* **Credit** (credit spread or covered call): per-share P/L is $B-E$.

Dollars are $\text{per-share P/L}\cdot n\cdot m$, and the return is
$\text{per-share P/L}/B$.

The summary reports:

* win rate, counting returns $>0$ as wins;
* mean winner and mean loser;
* expectancy, the mean return per trade;
* total dollars;
* for ticket-originated trades, the mean model +5% bounce projection, for
  comparison.

An empty journal reports *unavailable* rather than zeros.

## 22. Verification evidence

These checks were run against the actual functions with
$S=500$, $K=480$, $T=45/365$, $\sigma=0.32$, $r=0.042$, $q=0$.

| Check | Result |
|---|---|
| Call / put value | $C=34.94425$, $P=12.46519$ |
| $d_1$, $d_2$ | $0.46558$, $0.35322$ |
| Put–call parity residual $C-P-(Se^{-qT}-Ke^{-rT})$ | $2.8\times10^{-14}$ |
| Delta: closed form vs central difference | $0.679242$ vs $0.679242$ |
| Gamma: closed form vs second difference | $0.0063718$ vs $0.0063717$ |
| Theta/day: closed form vs time difference | $-0.258507$ vs $-0.258507$ |
| Vega/point: closed form vs volatility difference | $0.628449$ vs $0.628449$ |
| IV round trip: price at 32%, then invert | $0.3200000000000005$ |
| Constant-maturity IV: code vs hand formula | $0.333912$ vs $0.333912$ |
| 20-day realized volatility: code vs direct NumPy | identical |
| Alert levels for $c_0=30.78$ | $35.397,\ 38.475,\ 24.624$ |

Unit tests in `tests/test_pricing.py`, `tests/test_scanner.py`,
`tests/test_signals.py` and `tests/test_structures.py` cover these functions, including degenerate and rejected inputs.

## 23. Model limitations

* **Constant volatility.** Real IV varies by strike (skew) and by expiry. Swings
  uses each option's own IV, so the model fits that option's price, but its
  scenarios shift all volatilities by the same four points.
* **Continuous paths.** The model has no jumps. Earnings exclusion (Section 16)
  removes the largest scheduled jump risk; unscheduled news remains.
* **Constant $r$ and $q$.** These are dated user assumptions, not live
  rates. Discrete dividends are approximated by a continuous yield.
* **American exercise.** The model is exact for non-dividend calls and an
  approximation otherwise (Section 4.6).
* **Bid-side valuation.** The values are indicative; a real fill can be worse,
  especially in large size.
* **No fitted edge.** Strategy thresholds are conventions, not optimized or
  backtested parameters (Section 2).

## 24. References

* Black, F. and Scholes, M. (1973). "The Pricing of Options and Corporate
  Liabilities." *Journal of Political Economy* 81(3), 637–654.
* Merton, R. C. (1973). "Theory of Rational Option Pricing." *Bell Journal of
  Economics and Management Science* 4(1), 141–183.
* Barone-Adesi, G. and Whaley, R. E. (1987). "Efficient Analytic Approximation
  of American Option Values." *Journal of Finance* 42(2), 301–320.
* Brent, R. P. (1973). *Algorithms for Minimization without Derivatives.*
  Prentice-Hall, ch. 4.
* Cboe Global Markets (2019). *Cboe Volatility Index (VIX) White Paper.*
* Hull, J. C. *Options, Futures, and Other Derivatives.* Pearson (any recent
  edition): chapters on Black–Scholes–Merton, the Greeks, and volatility.
* Hutchinson, J. M., Lo, A. W. and Poggio, T. (1994). "A Nonparametric Approach
  to Pricing and Hedging Derivative Securities via Learning Networks." *Journal
  of Finance* 49(3), 851–889.
* Bailey, D. H., Borwein, J. M., López de Prado, M. and Zhu, Q. J. (2014).
  "Pseudo-Mathematics and Financial Charlatanism: The Effects of Backtest
  Overfitting on Out-of-Sample Performance." *Notices of the AMS* 61(5),
  458–471.
