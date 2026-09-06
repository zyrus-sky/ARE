# Meta-analysis with metafor (Viechtbauer 2010), the reference implementation in R: equal-effects and random-effects
# models, heterogeneity, prediction interval and forest-plot weights. Same inputs and outputs as the Python tool.

here <- dirname(sub("^--file=", "", grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)[1]))
source(file.path(here, "are_io.R"))
suppressPackageStartupMessages(library(metafor))

main <- function() {
  p <- params()
  df <- table_in("studies")
  study <- as.character(column(df, need(p, "study"), "study column"))
  measure <- param(p, "measure", "RR")
  method <- param(p, "tau_method", "DL")
  num <- function(key, role) suppressWarnings(as.numeric(column(df, need(p, key), role)))
  if (identical(param(p, "input", "effects"), "counts")) {
    # escalc adds 1/2 to every cell of a study with a zero cell (add = 1/2, to = "only0"), as the Python tool does
    es <- escalc(measure = measure, ai = num("events_treatment", "treatment events column"), n1i = num("n_treatment", "treatment total column"),
                 ci = num("events_control", "control events column"), n2i = num("n_control", "control total column"))
    log_scale <- measure %in% c("RR", "OR")
  } else {
    es <- escalc(measure = "GEN", yi = num("effect", "effect column"), sei = num("se", "standard error column"))
    log_scale <- FALSE
    measure <- "effect"
  }
  ok <- is.finite(es$yi) & is.finite(es$vi) & es$vi > 0
  if (sum(ok) < 2) tool_input_error("need at least two studies with an effect and a positive standard error")
  es <- es[ok, ]
  study <- study[ok]
  fe <- rma(yi, vi, data = es, method = "EE")
  re <- rma(yi, vi, data = es, method = method)
  z <- qnorm(0.975)
  lo <- es$yi - z * sqrt(es$vi)
  hi <- es$yi + z * sqrt(es$vi)
  forest <- data.frame(study = study, effect = rnd(es$yi), ci_lower = rnd(lo), ci_upper = rnd(hi),
                       weight_fixed = rnd(weights(fe)), weight_random = rnd(weights(re)), check.names = FALSE)
  if (log_scale) {
    forest[[measure]] <- rnd(exp(es$yi))
    forest[[paste0(measure, "_ci_lower")]] <- rnd(exp(lo))
    forest[[paste0(measure, "_ci_upper")]] <- rnd(exp(hi))
  }
  write_table("forest", forest)
  pr <- predict(re)
  ex <- function(x) if (log_scale) rnd(exp(x)) else NA_real_
  row <- function(model, m, tau2 = NA_real_, pi_lb = NA_real_, pi_ub = NA_real_) {
    data.frame(model = model, measure = measure, estimate = rnd(m$b[1]), se = rnd(m$se), ci_lower = rnd(m$ci.lb),
               ci_upper = rnd(m$ci.ub), z = rnd(m$zval), p = rnd(m$pval, 12), estimate_exp = ex(m$b[1]),
               ci_lower_exp = ex(m$ci.lb), ci_upper_exp = ex(m$ci.ub), tau2 = rnd(tau2), I2_percent = rnd(m$I2),
               Q = rnd(m$QE), Q_df = m$k - 1, Q_p = rnd(m$QEp, 12), prediction_lower = rnd(pi_lb),
               prediction_upper = rnd(pi_ub), check.names = FALSE)
  }
  pooled <- rbind(row("fixed", fe), row(sprintf("random (%s)", method), re, re$tau2, pr$pi.lb, pr$pi.ub))
  write_table("pooled", pooled)
  cat(sprintf("%d studies: fixed %.4f, random %.4f (tau2 %.4f, I2 %.1f%%) with metafor %s\n",
              re$k, fe$b[1], re$b[1], re$tau2, re$I2, as.character(packageVersion("metafor"))))
}

run(main)
