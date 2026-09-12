# Power analysis with pwr: sample size for a target power, or power for a sample size.

here <- dirname(sub("^--file=", "", grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)[1]))
source(file.path(here, "are_io.R"))
suppressPackageStartupMessages(library(pwr))

main <- function() {
  p <- params()
  test <- param(p, "test", "t_two_sample")
  effect <- as.numeric(need(p, "effect", "effect size"))
  alpha <- as.numeric(param(p, "alpha", 0.05))
  n_in <- param(p, "n")
  power_in <- param(p, "power")
  given_n <- !is.null(n_in) && is.finite(as.numeric(n_in)) && as.numeric(n_in) > 0
  if (!given_n && (is.null(power_in) || !(as.numeric(power_in) > 0 && as.numeric(power_in) < 1))) {
    tool_input_error("set a target power (between 0 and 1), or a sample size to compute the power")
  }
  n <- if (given_n) as.numeric(n_in) else NULL
  pw <- if (given_n) NULL else as.numeric(power_in)
  alt <- param(p, "alternative", "two.sided")
  k <- as.integer(param(p, "groups", 3))
  if (!is.finite(effect) || effect <= 0) tool_input_error("the effect size must be positive")
  res <- switch(test,
    t_two_sample = pwr::pwr.t.test(d = effect, n = n, sig.level = alpha, power = pw, type = "two.sample", alternative = alt),
    t_paired = pwr::pwr.t.test(d = effect, n = n, sig.level = alpha, power = pw, type = "paired", alternative = alt),
    t_one_sample = pwr::pwr.t.test(d = effect, n = n, sig.level = alpha, power = pw, type = "one.sample", alternative = alt),
    correlation = {
      if (effect >= 1) tool_input_error("a correlation must be below 1")
      pwr::pwr.r.test(r = effect, n = n, sig.level = alpha, power = pw, alternative = alt)
    },
    anova_oneway = pwr::pwr.anova.test(k = k, f = effect, n = n, sig.level = alpha, power = pw),
    tool_input_error(sprintf("unknown design %s", test)))
  groups <- switch(test, t_two_sample = 2L, anova_oneway = k, 1L)
  write_table("result", data.frame(
    test = test, effect = effect, alpha = alpha, power = rnd(res$power), n_per_group = rnd(res$n),
    n_per_group_rounded_up = as.integer(ceiling(res$n - 1e-9)), groups = groups,
    n_total = as.integer(ceiling(res$n - 1e-9)) * groups, alternative = if (test == "anova_oneway") NA else alt,
    solved_for = if (given_n) "power" else "n", check.names = FALSE))
  cat(sprintf("%s, effect %g, alpha %g: power %.3f with %.2f per group\n", test, effect, alpha, res$power, res$n))
}

run(main)
