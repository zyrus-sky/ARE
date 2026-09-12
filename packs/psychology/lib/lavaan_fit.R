# Shared by the lavaan tools: model text checks, fitting with readable errors, and fit measures as one row.

FIT_MEASURES <- c("chisq", "df", "pvalue", "cfi", "tli", "rmsea", "rmsea.ci.lower", "rmsea.ci.upper", "srmr", "aic", "bic")

lavaan_model <- function(p) {
  model <- need(p, "model", "lavaan model syntax")
  check_syntax(model, LAVAAN_FUNCTIONS, "model")
  model
}

fit_cfa <- function(model, data, ...) {
  withCallingHandlers(
    tryCatch(lavaan::cfa(model, data = data, ...), error = function(e) tool_input_error(paste("lavaan:", conditionMessage(e)))),
    warning = function(w) {
      cat("lavaan warning:", conditionMessage(w), "\n")
      invokeRestart("muffleWarning")
    })
}

fit_row <- function(fit) {
  fm <- lavaan::fitMeasures(fit)
  get <- function(name) {
    robust <- paste0(name, ".robust")     # MLR / WLSMV: robust versions when lavaan reports them
    scaled <- paste0(name, ".scaled")
    v <- if (robust %in% names(fm) && is.finite(fm[[robust]])) fm[[robust]] else if (scaled %in% names(fm) && is.finite(fm[[scaled]])) fm[[scaled]] else if (name %in% names(fm)) fm[[name]] else NA
    unname(v)
  }
  out <- lapply(FIT_MEASURES, function(m) if (m %in% c("aic", "bic")) unname(if (m %in% names(fm)) fm[[m]] else NA) else get(m))
  names(out) <- gsub(".", "_", FIT_MEASURES, fixed = TRUE)
  out <- lapply(out, function(v) if (is.null(v)) NA_real_ else rnd(v))
  out$df <- as.integer(round(as.numeric(out$df)))
  as.data.frame(out, check.names = FALSE)
}
