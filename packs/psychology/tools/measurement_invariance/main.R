# Measurement invariance across groups with lavaan: configural, metric, scalar (and strict) models, chi-square
# difference tests (lavTestLRT) and changes in CFI and RMSEA between consecutive levels.

here <- dirname(sub("^--file=", "", grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)[1]))
for (f in c("are_io.R", "syntax.R", "lavaan_fit.R")) source(file.path(here, f))
suppressPackageStartupMessages(library(lavaan))

main <- function() {
  p <- params()
  df <- table_in("data")
  model <- lavaan_model(p)
  group <- need(p, "group", "group column")
  g <- column(df, group, "group column")
  if (length(unique(g[!is.na(g)])) < 2) tool_input_error("the group column needs at least two groups")
  df <- df[!is.na(g), , drop = FALSE]
  estimator <- param(p, "estimator", "ML")
  levels <- list(configural = NULL, metric = "loadings", scalar = c("loadings", "intercepts"))
  if (identical(param(p, "up_to", "scalar"), "strict")) levels$strict <- c("loadings", "intercepts", "residuals")
  fits <- lapply(levels, function(eq) {
    if (is.null(eq)) fit_cfa(model, df, group = group, estimator = estimator)
    else fit_cfa(model, df, group = group, group.equal = eq, estimator = estimator)
  })
  rows <- lapply(names(fits), function(n) cbind(data.frame(model = n), fit_row(fits[[n]])))
  models <- do.call(rbind, rows)
  write_table("models", models)
  comps <- list()
  for (i in seq_along(fits)[-1]) {
    lrt <- lavaan::lavTestLRT(fits[[i - 1]], fits[[i]])
    col <- function(name) unname(lrt[[name]][2])
    comps[[i - 1]] <- data.frame(
      comparison = sprintf("%s vs %s", names(fits)[i], names(fits)[i - 1]),
      chisq_diff = rnd(col("Chisq diff")), df_diff = as.integer(col("Df diff")), p = rnd(col("Pr(>Chisq)"), 12),
      delta_cfi = rnd(models$cfi[i] - models$cfi[i - 1]), delta_rmsea = rnd(models$rmsea[i] - models$rmsea[i - 1]),
      check.names = FALSE)
  }
  write_table("comparisons", do.call(rbind, comps))
  cat(sprintf("%d groups (%s): %s\n", length(unique(df[[group]])), group,
              paste(sprintf("%s chi2(%d) = %.2f", models$model, models$df, models$chisq), collapse = "; ")))
}

run(main)
