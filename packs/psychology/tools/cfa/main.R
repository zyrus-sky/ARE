# Confirmatory factor analysis with lavaan: fit indices and every parameter with its standardised value.

here <- dirname(sub("^--file=", "", grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)[1]))
for (f in c("are_io.R", "syntax.R", "lavaan_fit.R")) source(file.path(here, f))
suppressPackageStartupMessages(library(lavaan))

main <- function() {
  p <- params()
  df <- table_in("data")
  model <- lavaan_model(p)
  estimator <- param(p, "estimator", "ML")
  fiml <- identical(param(p, "missing", "listwise"), "fiml")
  if (fiml && estimator == "WLSMV") tool_input_error("FIML needs the ML or MLR estimator")
  args <- list(estimator = estimator, std.lv = isTRUE(param(p, "std_lv", FALSE)), missing = if (fiml) "fiml" else "listwise")
  if (estimator == "WLSMV") args$ordered <- TRUE
  fit <- do.call(fit_cfa, c(list(model, df), args))
  write_table("fit", cbind(data.frame(n = lavaan::lavInspect(fit, "nobs"), estimator = estimator,
                                      converged = lavaan::lavInspect(fit, "converged")), fit_row(fit)))
  pe <- lavaan::parameterEstimates(fit, standardized = TRUE)
  write_table("estimates", data.frame(
    lhs = pe$lhs, op = pe$op, rhs = pe$rhs, est = rnd(pe$est), se = rnd(pe$se), z = rnd(pe$z), pvalue = rnd(pe$pvalue, 12),
    ci_lower = rnd(pe$ci.lower), ci_upper = rnd(pe$ci.upper), std_all = rnd(pe$std.all), check.names = FALSE))
  fm <- lavaan::fitMeasures(fit, c("chisq", "df", "cfi", "rmsea", "srmr"))
  cat(sprintf("n = %d: chi2(%d) = %.2f, CFI %.3f, RMSEA %.3f, SRMR %.3f\n", lavaan::lavInspect(fit, "nobs"),
              as.integer(fm[["df"]]), fm[["chisq"]], fm[["cfi"]], fm[["rmsea"]], fm[["srmr"]]))
}

run(main)
