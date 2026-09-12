# Psychology playbook

How to analyse and report psychological data with this pack. Ask follows it when a question is about questionnaires,
scales, factors, latent variables, repeated measures or study planning.

## Questionnaires and scales
- Score scales with **Scale scores**: name the reverse-keyed items and the answer range. Use the mean of answered
  items, and leave a score empty when fewer than about 80% of its items were answered. Do not use sum scores when
  items are missing unless they are prorated.
- Report **reliability** for every scale on the data at hand, not from the original paper.
  - Give Cronbach's α with its confidence interval and McDonald's ω.
  - α assumes equal loadings (tau-equivalence). When the loadings differ, ω is the better estimate (McNeish 2018).
  - Fixed cut-offs (α ≥ .70) are conventions, not laws. Very high α (≥ .95) can mean redundant items.
- Look at item-total correlations (r_drop) and α if an item is dropped. Do not drop items only to raise α without
  a content reason.

## Exploratory factor analysis
- Check suitability first: KMO ≥ .60 and a significant Bartlett test.
- Decide the number of factors with **parallel analysis**, not with "eigenvalues > 1". Report it next to the
  scree-type plot (observed vs simulated eigenvalues).
- Use an oblique rotation (oblimin or promax) unless factors are known to be uncorrelated. Report pattern loadings,
  communalities and the factor correlations.
- Use polychoric correlations for ordinal items with few answer options (≤ 5).

## Confirmatory factor analysis and SEM
- Report χ²(df) with p, CFI, TLI, RMSEA with its 90% CI, and SRMR, plus standardised loadings.
  - Hu & Bentler's (1999) cut-offs (CFI/TLI ≥ .95, RMSEA ≤ .06, SRMR ≤ .08) are rough guides; they depend on the model and the sample size.
  - With large samples χ² is almost always significant.
- Use MLR for non-normal continuous items, WLSMV for ordinal items, and FIML for missing data under MAR.
- Do not add correlated residuals or cross-loadings just to improve fit. Every modification needs a substantive reason and must be reported.
- **Measurement invariance** before comparing groups:
  - configural, then metric (equal loadings), then scalar (equal intercepts);
  - comparing latent means needs scalar invariance;
  - judge each step by Δχ² and by ΔCFI ≤ −.010 together with ΔRMSEA ≥ .015 (Chen 2007).

## Mediation
- Report the indirect effect with a percentile bootstrap CI (1000+ samples). Do not use the Sobel test or "causal
  steps" significance of each path.
- Mediation in cross-sectional data does not establish a causal order. Say so, and name plausible confounders
  (add them as covariates).

## Repeated measures and nested data
- Use a **linear mixed model** when observations are nested (trials in participants, pupils in classes, days in
  persons). Do not average repeated trials before a t-test or ANOVA.
- Random effects:
  - give each grouping factor at least a random intercept;
  - add random slopes for within-unit predictors that the design varies (Barr et al. 2013);
  - simplify when the fit is singular.
- Report fixed effects with Satterthwaite df, t and p; random-effect SDs and correlations; and the ICC for
  random-intercept models. Compare models that differ in fixed effects with ML, not REML.

## Study planning and reporting
- Justify sample size with **Power analysis** using an effect size from prior literature or the smallest effect of
  interest. Effects from small pilots are unreliable (Lakens 2022).
- Report effect sizes with confidence intervals for every test; correct for multiple comparisons when testing
  several outcomes.
- Follow APA 7 and the JARS reporting standards. Preregister confirmatory hypotheses and analysis plans, and label
  exploratory analyses as exploratory.
