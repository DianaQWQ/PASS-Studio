# Targeted checks for the corrected missing-value and input-validation rules.
if (.Platform$OS.type == "windows") {
  invisible(try(Sys.setlocale("LC_CTYPE", ""), silent = TRUE))
}
script_arg <- grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)
if (length(script_arg) != 1L) stop("Run this file with Rscript")
script_file <- normalizePath(sub("^--file=", "", script_arg), mustWork = TRUE)
project_dir <- normalizePath(file.path(dirname(script_file), ".."),
                             winslash = "/", mustWork = TRUE)
source(file.path(project_dir, "R", "acetylation.R"), encoding = "UTF-8")

values <- c(NA_real_, 2, 4, 1, 2, NA_real_)
stopifnot(identical(acetyl_fc(values), 2))
expected_p <- stats::t.test(log2(c(2, 4)), log2(c(1, 2)),
                            var.equal = TRUE)$p.value
stopifnot(isTRUE(all.equal(acetyl_pvalue(values), expected_p,
                           tolerance = 1e-14)))
stopifnot(is.na(acetyl_pvalue(c(NA_real_, 2, NA_real_, 1, 2, NA_real_))))

rejects <- function(expression) inherits(tryCatch(expression,
                                                  error = identity), "error")
stopifnot(rejects(acetyl_numeric_cell("bad", "Intensity SCRaV_1", 3L)))
stopifnot(rejects(acetyl_numeric_cell(NA_real_, "Intensity SCRaV_1", 3L)))
stopifnot(rejects(acetyl_numeric_cell(-1, "Intensity SCRaV_1", 3L)))
stopifnot(identical(acetyl_numeric_cell(NA_real_, "LFQ intensity SCRaV_1",
                                              2L, allow_missing = TRUE), 0))
cat("PASS: acetyl missing-value FC/P and invalid-input checks\n")
