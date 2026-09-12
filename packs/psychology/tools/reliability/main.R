# Internal consistency: Cronbach's alpha (Feldt CI), standardised alpha, McDonald's omega (total) from a one-factor
# model, average inter-item correlation, and item statistics (psych::alpha, psych::omega, psych::fa).

here <- dirname(sub("^--file=", "", grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)[1]))
source(file.path(here, "are_io.R"))
source(file.path(here, "items.R"))
suppressPackageStartupMessages({
  library(psych)
  library(GPArotation)
})

main <- function() {
  p <- params()
  X <- item_matrix(table_in("data"), p, min_items = 2)
  X <- X[stats::complete.cases(X), , drop = FALSE]
  if (nrow(X) < 3) tool_input_error("fewer than 3 participants answered every item")
  k <- ncol(X)
  a <- suppressMessages(suppressWarnings(psych::alpha(X, check.keys = FALSE, warnings = FALSE)))
  ci <- tryCatch(psych::alpha.ci(a$total$raw_alpha, n.obs = nrow(X), n.var = k, digits = 6),
                 error = function(e) list(lower.ci = NA, upper.ci = NA))
  om <- if (k >= 3) tryCatch(suppressMessages(suppressWarnings(psych::omega(X, nfactors = 1, plot = FALSE))),
                             error = function(e) NULL) else NULL
  f1 <- tryCatch(suppressWarnings(psych::fa(X, nfactors = 1, fm = "minres")), error = function(e) NULL)
  loading <- if (is.null(f1)) rep(NA_real_, k) else as.numeric(unclass(f1$loadings)[, 1])
  if (!is.null(f1) && sum(loading, na.rm = TRUE) < 0) loading <- -loading
  write_table("summary", data.frame(
    n = nrow(X), items = k, alpha = rnd(a$total$raw_alpha), alpha_ci_lower = rnd(unlist(ci$lower.ci)[1]),
    alpha_ci_upper = rnd(unlist(ci$upper.ci)[1]), std_alpha = rnd(a$total$std.alpha),
    omega_total = rnd(if (is.null(om)) NA else om$omega.tot), average_r = rnd(a$total$average_r),
    mean = rnd(mean(rowMeans(X))), sd = rnd(stats::sd(rowMeans(X))), check.names = FALSE))
  write_table("items", data.frame(
    item = colnames(X), mean = rnd(colMeans(X)), sd = rnd(apply(X, 2, stats::sd)), r_drop = rnd(a$item.stats$r.drop),
    alpha_if_dropped = rnd(a$alpha.drop$raw_alpha), loading = rnd(loading), check.names = FALSE))
  cat(sprintf("%d items, %d participants: alpha %.3f, omega %.3f\n", k, nrow(X), a$total$raw_alpha,
              if (is.null(om)) NA else om$omega.tot))
}

run(main)
