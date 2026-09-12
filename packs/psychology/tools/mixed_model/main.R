# Linear mixed model with lme4 and lmerTest (Satterthwaite degrees of freedom for the fixed effects).

here <- dirname(sub("^--file=", "", grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)[1]))
for (f in c("are_io.R", "syntax.R")) source(file.path(here, f))
suppressPackageStartupMessages({
  library(lme4)
  library(lmerTest)
})

main <- function() {
  p <- params()
  df <- table_in("data")
  formula <- need(p, "formula", "model formula")
  check_syntax(formula, FORMULA_FUNCTIONS, "formula")
  if (!grepl("\\|", formula)) tool_input_error("add at least one random effect, e.g. (1 | participant)")
  reml <- !identical(param(p, "estimation", "REML"), "ML")
  msgs <- character(0)
  fit <- withCallingHandlers(
    tryCatch(lmerTest::lmer(stats::as.formula(formula), data = df, REML = reml),
             error = function(e) tool_input_error(paste("lme4:", conditionMessage(e)))),
    warning = function(w) { msgs <<- c(msgs, conditionMessage(w)); invokeRestart("muffleWarning") },
    message = function(m) { msgs <<- c(msgs, trimws(conditionMessage(m))); invokeRestart("muffleMessage") })
  for (m in unique(msgs)) cat("lme4:", m, "\n")
  co <- stats::coef(summary(fit))
  dfs <- if ("df" %in% colnames(co)) co[, "df"] else rep(NA_real_, nrow(co))
  crit <- stats::qt(0.975, dfs)
  write_table("fixed", data.frame(
    term = rownames(co), estimate = rnd(co[, "Estimate"]), se = rnd(co[, "Std. Error"]), df = rnd(dfs, 3),
    t = rnd(co[, "t value"]), p = rnd(if ("Pr(>|t|)" %in% colnames(co)) co[, "Pr(>|t|)"] else NA, 12),
    ci_lower = rnd(co[, "Estimate"] - crit * co[, "Std. Error"]), ci_upper = rnd(co[, "Estimate"] + crit * co[, "Std. Error"]),
    check.names = FALSE))
  vc <- as.data.frame(lme4::VarCorr(fit))
  var_rows <- vc[is.na(vc$var2), ]
  random <- data.frame(group = var_rows$grp, term = ifelse(is.na(var_rows$var1), "Residual", var_rows$var1),
                       variance = rnd(var_rows$vcov), sd = rnd(var_rows$sdcor), correlation = NA_real_, check.names = FALSE)
  cor_rows <- vc[!is.na(vc$var2), ]
  if (nrow(cor_rows)) {
    random <- rbind(random, data.frame(group = cor_rows$grp, term = sprintf("cor(%s, %s)", cor_rows$var1, cor_rows$var2),
                                       variance = NA_real_, sd = NA_real_, correlation = rnd(cor_rows$sdcor), check.names = FALSE))
  }
  write_table("random", random)
  icc <- NA_real_
  intercept_only <- nrow(var_rows) == 2 && all(var_rows$var1[!is.na(var_rows$var1)] == "(Intercept)")
  if (intercept_only) icc <- var_rows$vcov[1] / sum(var_rows$vcov)
  ngr <- lme4::ngrps(fit)
  write_table("fit", data.frame(
    n_obs = stats::nobs(fit), groups = paste(sprintf("%s: %d", names(ngr), ngr), collapse = "; "),
    estimation = if (reml) "REML" else "ML", reml_criterion = rnd(if (reml) lme4::REMLcrit(fit) else NA),
    loglik = rnd(as.numeric(stats::logLik(fit))), aic = rnd(stats::AIC(fit)), bic = rnd(stats::BIC(fit)), icc = rnd(icc),
    singular = lme4::isSingular(fit), check.names = FALSE))
  cat(sprintf("%d observations; %s; %s%s\n", stats::nobs(fit), paste(sprintf("%s: %d", names(ngr), ngr), collapse = ", "),
              if (reml) "REML" else "ML", if (lme4::isSingular(fit)) " (singular fit: simplify the random effects)" else ""))
}

run(main)
