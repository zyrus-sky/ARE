# Exploratory factor analysis (psych): KMO and Bartlett's test, parallel analysis, extraction and rotation.
# Factors are ordered by the variance they explain and signed so that their loadings are mostly positive.

here <- dirname(sub("^--file=", "", grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)[1]))
source(file.path(here, "are_io.R"))
source(file.path(here, "items.R"))
suppressPackageStartupMessages({
  library(psych)
  library(GPArotation)
})

main <- function() {
  p <- params()
  X <- item_matrix(table_in("data"), p, min_items = 3)
  X <- X[stats::complete.cases(X), , drop = FALSE]
  if (nrow(X) < ncol(X) + 2) tool_input_error("too few complete rows for a factor analysis of these items")
  fm <- param(p, "fm", "minres")
  rotate <- param(p, "rotate", "oblimin")
  cor_type <- if (identical(param(p, "correlation", "pearson"), "polychoric")) "poly" else "cor"
  R <- if (cor_type == "poly") suppressWarnings(psych::polychoric(X)$rho) else stats::cor(X)
  kmo <- psych::KMO(R)$MSA
  bart <- psych::cortest.bartlett(R, n = nrow(X))
  set.seed(as.integer(param(p, "seed", 1)))
  pa <- suppressMessages(suppressWarnings(psych::fa.parallel(X, fm = fm, fa = "fa", plot = FALSE, n.iter = 50, cor = cor_type)))
  nf <- as.integer(param(p, "nfactors", 0))
  if (is.na(nf) || nf <= 0) nf <- max(1L, as.integer(pa$nfact))
  f <- suppressWarnings(psych::fa(X, nfactors = nf, fm = fm, rotate = rotate, cor = cor_type))
  L <- matrix(unclass(f$loadings), nrow = ncol(X))
  Phi <- if (is.null(f$Phi)) diag(nf) else as.matrix(f$Phi)
  order <- order(colSums(L^2), decreasing = TRUE)
  signs <- ifelse(colSums(L[, order, drop = FALSE]) < 0, -1, 1)
  L <- sweep(L[, order, drop = FALSE], 2, signs, `*`)
  Phi <- diag(signs, nf) %*% Phi[order, order, drop = FALSE] %*% diag(signs, nf)
  names_f <- paste0("F", seq_len(nf))
  loadings <- data.frame(item = colnames(X), check.names = FALSE)
  for (j in seq_len(nf)) loadings[[names_f[j]]] <- rnd(L[, j])
  loadings$communality <- rnd(f$communality)
  loadings$uniqueness <- rnd(f$uniquenesses)
  write_table("loadings", loadings)
  corr <- data.frame(factor = names_f, check.names = FALSE)
  for (j in seq_len(nf)) corr[[names_f[j]]] <- rnd(Phi[, j])
  write_table("factor_correlations", corr)
  write_table("fit", data.frame(
    n = nrow(X), items = ncol(X), n_factors = nf, parallel_factors = pa$nfact, extraction = fm, rotation = rotate,
    kmo = rnd(kmo), bartlett_chi2 = rnd(bart$chisq), bartlett_df = bart$df, bartlett_p = rnd(bart$p.value, 12),
    rmsea = rnd(if (is.null(f$RMSEA)) NA else f$RMSEA[1]), tli = rnd(if (is.null(f$TLI)) NA else f$TLI),
    bic = rnd(if (is.null(f$BIC)) NA else f$BIC), variance_explained = rnd(sum(L^2) / ncol(X)), check.names = FALSE))
  k <- min(length(pa$fa.values), length(pa$fa.sim))
  write_table("eigen", data.frame(factor = seq_len(k), eigen_observed = rnd(pa$fa.values[seq_len(k)]),
                                  eigen_simulated = rnd(pa$fa.sim[seq_len(k)])))
  cat(sprintf("%d items, %d participants: %d factor(s) (parallel analysis suggests %d), KMO %.2f\n",
              ncol(X), nrow(X), nf, pa$nfact, kmo))
}

run(main)
