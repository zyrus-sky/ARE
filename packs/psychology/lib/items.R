# Item matrices for questionnaire tools: the chosen item columns as numbers, answers outside the scale range set to
# missing, and reverse-keyed items flipped (min + max - answer).

item_matrix <- function(df, p, min_items = 1) {
  items <- as.character(unlist(need(p, "items", "item columns")))
  if (length(items) < min_items) tool_input_error(sprintf("choose at least %d item columns", min_items))
  reverse <- as.character(unlist(param(p, "reverse", character(0))))
  stray <- setdiff(reverse, items)
  if (length(stray) > 0) tool_input_error(sprintf("reverse-keyed item(s) %s are not among the items", paste(stray, collapse = ", ")))
  X <- vapply(items, function(i) suppressWarnings(as.numeric(column(df, i, "item column"))), numeric(nrow(df)))
  X <- matrix(X, nrow = nrow(df), dimnames = list(NULL, items))
  if (length(reverse) > 0) {
    lo <- as.numeric(param(p, "scale_min", 1))
    hi <- as.numeric(param(p, "scale_max", 5))
    if (!is.finite(lo) || !is.finite(hi) || hi <= lo) tool_input_error("set the lowest and highest answer options of the scale")
    outside <- !is.na(X) & (X < lo | X > hi)
    if (any(outside)) {
      cat(sum(outside), sprintf("answer(s) outside %g-%g were treated as missing\n", lo, hi))
      X[outside] <- NA
    }
    for (r in reverse) X[, r] <- lo + hi - X[, r]
  }
  attr(X, "reversed") <- reverse
  X
}
