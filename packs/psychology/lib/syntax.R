# Model formulas (lme4) and model syntax (lavaan) are parsed as R code by those packages. Only names, numbers,
# operators and a short list of functions are accepted, so a model text cannot call anything else (it would still be
# confined to the sandbox; this keeps a pasted or generated model from doing more than describing a model).

FORMULA_FUNCTIONS <- c("log", "exp", "sqrt", "scale", "poly", "factor", "offset")
LAVAAN_FUNCTIONS <- c("c", "start", "equal", "label", "lbl", "fixed", "abs", "exp", "log", "sqrt")

check_syntax <- function(text, allowed, what = "formula") {
  if (!is.character(text) || length(text) != 1 || !nzchar(trimws(text))) tool_input_error(sprintf("write the %s", what))
  if (grepl("`|\\$|@|::|<-|->|\\{|\\}|\\[|\\]|\\\\", text)) {
    tool_input_error(sprintf("the %s may only contain variable names, numbers and model operators", what))
  }
  calls <- regmatches(text, gregexpr("[A-Za-z_.][A-Za-z0-9_.]*[[:space:]]*\\(", text))[[1]]
  calls <- unique(sub("[[:space:]]*\\($", "", calls))
  bad <- setdiff(calls, allowed)
  if (length(bad) > 0) {
    tool_input_error(sprintf("the %s calls %s; allowed functions: %s", what, paste(bad, collapse = ", "), paste(allowed, collapse = ", ")))
  }
  invisible(text)
}
