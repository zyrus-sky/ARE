# Kaplan-Meier curves, median survival and the log-rank test with R's survival package (survfit, survdiff).
# Same inputs and outputs as the Python tool; confidence bands use the log-log transform, as lifelines does.

here <- dirname(sub("^--file=", "", grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)[1]))
source(file.path(here, "are_io.R"))
suppressPackageStartupMessages(library(survival))

main <- function() {
  p <- params()
  df <- table_in("data")
  t <- suppressWarnings(as.numeric(column(df, need(p, "time", "follow-up time column"), "time column")))
  e <- binary01(column(df, need(p, "event", "event column"), "event column"), param(p, "event_value"), "event column")
  g <- if (is.null(param(p, "group"))) rep("all", nrow(df)) else as.character(column(df, param(p, "group"), "group column"))
  keep <- !is.na(t) & !is.na(e) & t >= 0 & !is.na(g)
  if (any(!keep)) cat(sum(!keep), "row(s) without a valid time or event were left out\n")
  t <- t[keep]
  e <- e[keep]
  g <- g[keep]
  conf <- as.numeric(param(p, "confidence", 0.95))
  curves <- list()
  summ <- list()
  for (name in sort(unique(g), method = "radix")) {
    m <- g == name
    fit <- survfit(Surv(t[m], e[m]) ~ 1, conf.int = conf, conf.type = "log-log")
    s <- summary(fit, censored = TRUE)
    curves[[name]] <- data.frame(group = name, time = c(0, s$time), survival = rnd(c(1, s$surv)),
                                 ci_lower = rnd(c(1, s$lower)), ci_upper = rnd(c(1, s$upper)),
                                 at_risk = c(sum(m), s$n.risk), events = c(0, s$n.event))
    tab <- summary(fit)$table
    summ[[name]] <- data.frame(group = name, n = sum(m), events = sum(e[m]), median = rnd(tab[["median"]]),
                               median_ci_lower = rnd(tab[[grep("LCL$", names(tab), value = TRUE)[1]]]),
                               median_ci_upper = rnd(tab[[grep("UCL$", names(tab), value = TRUE)[1]]]))
  }
  summary_df <- do.call(rbind, summ)
  if (length(unique(g)) > 1) {
    sd <- survdiff(Surv(t, e) ~ g)
    dof <- length(sd$n) - 1
    summary_df$logrank_chi2 <- rnd(sd$chisq)
    summary_df$logrank_df <- dof
    summary_df$logrank_p <- rnd(pchisq(sd$chisq, dof, lower.tail = FALSE), 10)
  }
  write_table("curves", do.call(rbind, curves))
  write_table("summary", summary_df)
  cat(sprintf("%d group(s), %d events in %d subjects (survival %s)\n", length(summ), sum(e), length(t),
              as.character(packageVersion("survival"))))
}

run(main)
