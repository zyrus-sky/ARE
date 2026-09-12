# Input/output helpers for pack tools written in R (the ARE adapter contract, services/blocks/adapter.py).
#
# Inputs: <in>/<port>.csv (tables), <in>/<port>/ (files), <in>/<port>.json. Parameters: <in>/.are/params.json.
# Outputs: <out>/<port>.csv, <out>/<port>/, <out>/<port>.json. ARE_IN / ARE_OUT override the folders for local tests.
# A tool sources this file from its own folder and ends with run(main).

ARE_IN <- Sys.getenv("ARE_IN", "/in")
ARE_OUT <- Sys.getenv("ARE_OUT", "/out")

# A problem with the user's inputs or parameters: run() shows the message on the node instead of a traceback.
tool_input_error <- function(msg) {
  stop(structure(class = c("tool_input_error", "error", "condition"), list(message = msg, call = NULL)))
}

params <- function() {
  f <- file.path(ARE_IN, ".are", "params.json")
  if (file.exists(f)) jsonlite::fromJSON(f, simplifyVector = TRUE) else list()
}

# The parameter's value, or `default` when it is missing or empty.
param <- function(p, key, default = NULL) {
  v <- p[[key]]
  if (is.null(v) || length(v) == 0 || (is.character(v) && all(!nzchar(v)))) default else v
}

need <- function(p, key, what = "") {
  v <- param(p, key)
  if (is.null(v)) tool_input_error(sprintf("set the '%s' parameter%s", key, if (nzchar(what)) sprintf(" (%s)", what) else ""))
  v
}

table_in <- function(port) {
  f <- file.path(ARE_IN, paste0(port, ".csv"))
  if (!file.exists(f)) tool_input_error(sprintf("connect a table to input '%s'", port))
  utils::read.csv(f, check.names = FALSE, stringsAsFactors = FALSE)
}

column <- function(df, name, role = "column") {
  if (!name %in% names(df)) {
    tool_input_error(sprintf("%s '%s' is not in the input (columns: %s)", role, name, paste(utils::head(names(df), 20), collapse = ", ")))
  }
  df[[name]]
}

files_in <- function(port, suffixes = NULL) {
  folder <- file.path(ARE_IN, port)
  if (!dir.exists(folder)) tool_input_error(sprintf("connect files to input '%s'", port))
  found <- sort(list.files(folder, recursive = TRUE, full.names = TRUE))
  if (!is.null(suffixes)) found <- found[grepl(paste0("(", paste(gsub(".", "\\.", suffixes, fixed = TRUE), collapse = "|"), ")$"), tolower(found))]
  if (length(found) == 0) tool_input_error(sprintf("no %s files on input '%s'", paste(suffixes, collapse = "/"), port))
  found
}

out_dir <- function(port) {
  d <- file.path(ARE_OUT, port)
  dir.create(d, showWarnings = FALSE, recursive = TRUE)
  d
}

write_table <- function(port, df) {
  dir.create(ARE_OUT, showWarnings = FALSE, recursive = TRUE)
  utils::write.csv(df, file.path(ARE_OUT, paste0(port, ".csv")), row.names = FALSE, na = "")
}

write_json_out <- function(port, value) {
  dir.create(ARE_OUT, showWarnings = FALSE, recursive = TRUE)
  jsonlite::write_json(value, file.path(ARE_OUT, paste0(port, ".json")), auto_unbox = TRUE, digits = NA, na = "null")
}

# 0/1 from a binary column: numbers, logicals or two labels (`positive` names the event label; otherwise the second
# label in sorted order counts as the event, as in are_io.py).
binary01 <- function(x, positive = NULL, role = "column") {
  present <- !is.na(x) & nzchar(as.character(x))
  if (!is.null(positive) && nzchar(as.character(positive))) {
    return(ifelse(present, as.integer(as.character(x) == as.character(positive)), NA_integer_))
  }
  if (is.logical(x)) return(as.integer(x))
  num <- suppressWarnings(as.numeric(as.character(x)))
  if (all(!is.na(num[present])) && all(num[present] %in% c(0, 1))) return(ifelse(present, as.integer(num), NA_integer_))
  labels <- sort(unique(as.character(x[present])), method = "radix")
  if (length(labels) != 2) tool_input_error(sprintf("%s must have two values (found %d); set which one is the event", role, length(labels)))
  ifelse(present, as.integer(as.character(x) == labels[2]), NA_integer_)
}

# Round for tidy output tables; non-finite values stay empty.
rnd <- function(x, digits = 6) {
  x <- as.numeric(x)
  ifelse(is.finite(x), round(x, digits), NA_real_)
}

run <- function(main) {
  tryCatch(main(), tool_input_error = function(e) {
    message("ERROR: ", conditionMessage(e))
    quit(save = "no", status = 2)
  })
}
