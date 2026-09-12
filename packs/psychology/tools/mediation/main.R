# Simple mediation X -> M -> Y (optional covariates) as a lavaan path model, with percentile bootstrap intervals.

here <- dirname(sub("^--file=", "", grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)[1]))
source(file.path(here, "are_io.R"))
suppressPackageStartupMessages(library(lavaan))

main <- function() {
  p <- params()
  df <- table_in("data")
  num <- function(key, role) suppressWarnings(as.numeric(column(df, need(p, key), role)))
  d <- data.frame(X = num("x", "predictor column"), M = num("m", "mediator column"), Y = num("y", "outcome column"))
  covs <- as.character(unlist(param(p, "covariates", character(0))))
  cnames <- character(0)
  for (i in seq_along(covs)) {
    cnames[i] <- sprintf("C%d", i)
    d[[cnames[i]]] <- suppressWarnings(as.numeric(column(df, covs[i], "covariate column")))
  }
  d <- d[stats::complete.cases(d), , drop = FALSE]
  if (nrow(d) < 10) tool_input_error("fewer than 10 complete rows")
  plus <- if (length(cnames)) paste(" +", paste(cnames, collapse = " + ")) else ""
  model <- paste0("M ~ a*X", plus, "\nY ~ b*M + c*X", plus, "\nindirect := a*b\ntotal := c + a*b")
  B <- as.integer(param(p, "bootstrap", 1000))
  level <- as.numeric(param(p, "ci_level", 0.95))
  set.seed(as.integer(param(p, "seed", 1)))
  fit <- if (B > 0) lavaan::sem(model, data = d, se = "bootstrap", bootstrap = B) else lavaan::sem(model, data = d)
  pe <- lavaan::parameterEstimates(fit, level = level, boot.ci.type = if (B > 0) "perc" else "norm")
  pick <- function(label) pe[pe$label == label, ][1, ]
  paths <- c(a = sprintf("%s -> %s", p$x, p$m), b = sprintf("%s -> %s", p$m, p$y), c = sprintf("%s -> %s (direct)", p$x, p$y),
             indirect = sprintf("%s -> %s -> %s", p$x, p$m, p$y), total = sprintf("%s -> %s (total)", p$x, p$y))
  rows <- lapply(names(paths), function(lab) {
    r <- pick(lab)
    data.frame(effect = if (lab == "c") "direct" else lab, path = paths[[lab]], estimate = rnd(r$est), se = rnd(r$se),
               z = rnd(r$z), p = rnd(r$pvalue, 12), ci_lower = rnd(r$ci.lower), ci_upper = rnd(r$ci.upper), check.names = FALSE)
  })
  write_table("effects", do.call(rbind, rows))
  ind <- pick("indirect")
  cat(sprintf("n = %d: indirect effect %.3f [%.3f, %.3f] (%s)\n", nrow(d), ind$est, ind$ci.lower, ind$ci.upper,
              if (B > 0) sprintf("%d bootstrap samples", B) else "delta method"))
}

run(main)
