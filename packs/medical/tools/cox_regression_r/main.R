# Cox proportional-hazards regression with R's survival package (coxph, Efron ties) and the proportional-hazards
# test (cox.zph, rank transform). Same inputs and outputs as the Python tool.

here <- dirname(sub("^--file=", "", grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)[1]))
source(file.path(here, "are_io.R"))
suppressPackageStartupMessages(library(survival))

# Numeric covariates with more than two values stay numeric; others become indicators of each level against the
# first (sorted) level, named as the Python tool names them.
design <- function(df, covariates) {
  parts <- list()
  for (c in covariates) {
    x <- column(df, c, "covariate")
    present <- !is.na(x) & nzchar(as.character(x))
    num <- suppressWarnings(as.numeric(as.character(x)))
    if (all(!is.na(num[present])) && length(unique(x[present])) > 2) {
      parts[[c]] <- num
    } else {
      levels <- sort(unique(as.character(x[present])), method = "radix")
      if (length(levels) < 2) tool_input_error(sprintf("covariate '%s' has a single value", c))
      for (lv in levels[-1]) {
        parts[[sprintf("%s=%s (vs %s)", c, lv, levels[1])]] <- ifelse(present, as.numeric(as.character(x) == lv), NA_real_)
      }
    }
  }
  as.data.frame(parts, check.names = FALSE)
}

main <- function() {
  p <- params()
  df <- table_in("data")
  covs <- as.character(unlist(need(p, "covariates", "covariate columns")))
  X <- design(df, covs)
  terms <- names(X)
  X$.T <- suppressWarnings(as.numeric(column(df, need(p, "time", "time column"), "time column")))
  X$.E <- binary01(column(df, need(p, "event", "event column"), "event column"), param(p, "event_value"), "event column")
  strata_col <- param(p, "strata")
  if (!is.null(strata_col)) X$.S <- as.character(column(df, strata_col, "strata column"))
  before <- nrow(X)
  X <- X[stats::complete.cases(X), , drop = FALSE]
  if (nrow(X) < before) cat(before - nrow(X), "row(s) with missing values were left out\n")
  if (sum(X$.E) < 2) tool_input_error("fewer than 2 events: a Cox model cannot be fitted")
  rhs <- paste(sprintf("`%s`", terms), collapse = " + ")
  if (!is.null(strata_col)) rhs <- paste(rhs, "+ strata(.S)")
  fit <- coxph(stats::as.formula(paste("Surv(.T, .E) ~", rhs)), data = X, ties = "efron")
  s <- summary(fit)
  co <- s$coefficients
  ci <- s$conf.int
  write_table("hazard_ratios", data.frame(
    term = gsub("`", "", rownames(co)), coef = rnd(co[, "coef"]), hazard_ratio = rnd(co[, "exp(coef)"]),
    hr_ci_lower = rnd(ci[, "lower .95"]), hr_ci_upper = rnd(ci[, "upper .95"]), se = rnd(co[, "se(coef)"]),
    z = rnd(co[, "z"]), p = rnd(co[, "Pr(>|z|)"], 10), check.names = FALSE))
  write_table("fit", data.frame(
    measure = c("subjects", "events", "concordance", "partial_log_likelihood", "likelihood_ratio_chi2",
                "likelihood_ratio_df", "likelihood_ratio_p"),
    value = c(fit$n, fit$nevent, rnd(s$concordance[[1]]), rnd(fit$loglik[2]), rnd(s$logtest[["test"]]),
              s$logtest[["df"]], rnd(s$logtest[["pvalue"]], 10))))
  ph <- tryCatch({
    z <- cox.zph(fit, transform = "rank")$table
    data.frame(term = gsub("`", "", rownames(z)), test_statistic = rnd(z[, "chisq"]), df = z[, "df"], p = rnd(z[, "p"], 10))
  }, error = function(err) data.frame(term = "(not computed)", test_statistic = NA, df = NA, p = NA, note = substr(conditionMessage(err), 1, 200)))
  write_table("ph_test", ph)
  cat(sprintf("Cox model on %d subjects, %d events, concordance %.3f (survival %s)\n", fit$n, fit$nevent,
              s$concordance[[1]], as.character(packageVersion("survival"))))
}

run(main)
