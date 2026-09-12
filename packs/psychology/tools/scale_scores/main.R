# Questionnaire scale scores: reverse keying, mean or prorated sum of the answered items, a minimum share answered.

here <- dirname(sub("^--file=", "", grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)[1]))
source(file.path(here, "are_io.R"))
source(file.path(here, "items.R"))

main <- function() {
  p <- params()
  df <- table_in("data")
  X <- item_matrix(df, p)
  answered <- rowSums(!is.na(X)) / ncol(X)
  share <- as.numeric(param(p, "min_answered", 0.8))
  m <- rowMeans(X, na.rm = TRUE)
  m[answered == 0 | answered < share - 1e-9] <- NA
  method <- param(p, "method", "mean")
  score <- if (identical(method, "sum")) m * ncol(X) else m
  name <- param(p, "score_name", "score")
  df[[name]] <- rnd(score)
  write_table("scores", df)
  scored <- score[!is.na(score)]
  write_table("summary", data.frame(
    score = name, items = ncol(X), reversed = length(attr(X, "reversed")), method = method, n = nrow(df),
    n_scored = length(scored), mean = rnd(if (length(scored)) mean(scored) else NA),
    sd = rnd(if (length(scored) > 1) stats::sd(scored) else NA),
    min = rnd(if (length(scored)) min(scored) else NA), max = rnd(if (length(scored)) max(scored) else NA), check.names = FALSE))
  cat(sprintf("%s: %d of %d participants scored (%d items, %d reversed)\n", name, length(scored), nrow(df), ncol(X),
              length(attr(X, "reversed"))))
}

run(main)
