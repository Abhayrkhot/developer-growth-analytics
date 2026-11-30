# Pre-registration: onboarding_v1

Written and committed before the experiment receives any traffic. The analysis
(`dga-analytics report --experiment onboarding_v1`) implements exactly this plan; any change to
it after launch is a new commit with a reason, listed at the end of this file.

## Question

Does putting the demo directly under the article title, pre-filled with an example and runnable
in one click, make more readers run it successfully?

| Arm | What the reader sees |
|---|---|
| control | The demo where the article introduces it, mid-article, with an empty input and example chips |
| treatment | The same demo directly under the article header, pre-filled with the first example, "Run this example" as the primary button; the mid-article spot links back up to it |

Nothing else differs: same article text, same service, same examples.

## Design

- **Unit**: visitor (`dga_uid`, a random first-party id). Assignment is
  `bucket(sha256("onboarding_v1:onboarding-v1-2026-12:<visitor id>"))` against a 50/50 split,
  computed at the edge before the page renders, and recomputed in the analysis.
- **Population**: visitors who render an article that has a demo (`experiment_exposed`), from
  their first exposure. Known bots are not assigned.
- **Analysis arm**: the arm recomputed from the visitor id (intention to treat). Exposures logged
  under a different arm are counted and reported; above 0.5% of units the run is invalid.

## Metrics

- **Primary: activation.** At least one successful demo run within 24 hours of the visitor's
  first exposure, from the demo service's own run log (`app.demo_runs`), so readers whose
  browsers block analytics are counted. Units are analysed only once their 24-hour window has
  closed.
- **Secondary**: share who read the article (60% depth, 30 s active), share who click through to
  the repository, successful runs per activated visitor.
- **Guardrails** (the treatment fails if any is breached):
  - demo failure rate (rejected, timed out or failed runs) no more than 2 points above control;
  - LCP p75 from real readers below 2.5 s in both arms;
  - sample ratio: chi-square p >= 0.001.

## Sample size and stopping

- Planning assumption: 24% baseline activation, 6-point minimum detectable effect (24% to 30%).
  This is an assumption for sizing, not a measured baseline.
- A fixed-horizon test at alpha 0.05 and 80% power would need 859 visitors per arm. Because a new
  site's traffic is slow and the result will be checked daily, the decision uses the mixture
  SPRT (tau = 0.06), whose p-value stays valid under continuous monitoring. In simulation it has
  48% power at 859 per arm and 88% at 1,718 per arm (`results/experiments/validation.json`), so
  the run continues to at most **1,718 per arm**, or **8 weeks**, whichever comes first.
- **Stop early** only when the always-valid p-value is below 0.05 and no guardrail is breached.
- If the maximum is reached without a decision, the result is reported as inconclusive with its
  confidence interval. It is not rerun with a different metric.

## Decision rule

- Ship treatment if the always-valid p-value < 0.05, the confidence sequence's lower bound is
  above 0, and every guardrail holds.
- Keep control if the confidence sequence's upper bound falls below 0, or a guardrail fails.
- Otherwise: inconclusive.

## Secondary analysis

The regression-adjusted estimate (Lin, 2013; covariates: first-touch channel, landing article,
returning visitor) is reported next to the unadjusted one. In validation it reduced variance by
about 3% on this kind of metric, so it does not drive the decision.

## Changes after launch

None yet.
