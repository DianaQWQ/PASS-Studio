#!/usr/bin/env Rscript
if (.Platform$OS.type == "windows") {
  invisible(try(Sys.setlocale("LC_CTYPE", ""), silent = TRUE))
}
script_arg <- grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)
stopifnot(length(script_arg) == 1L)
script_file <- normalizePath(sub("^--file=", "", script_arg), mustWork = TRUE)
project <- normalizePath(file.path(dirname(script_file), ".."), winslash = "/")
.libPaths(c(file.path(project, ".Rlib"), .libPaths()))
source(file.path(project, "R", "config.R"), encoding = "UTF-8")
source(file.path(project, "R", "proteomics.R"), encoding = "UTF-8")
source(file.path(project, "R", "protein_report.R"), encoding = "UTF-8")
source(file.path(project, "R", "volcano.R"), encoding = "UTF-8")

analysis <- read_analysis_config(file.path(project, "config", "analysis-defaults.csv"))
design <- read_sample_design(file.path(project, "config", "sample-design.csv"), analysis)
preset <- read_plot_config(file.path(project, "config", "plot-starter.csv"))
raw <- data.frame(
  "Protein accession" = paste0("P", 1:4),
  "Protein description" = rep("synthetic", 4),
  "Gene name" = paste0("G", 1:4),
  "Unique peptides" = rep(2, 4),
  check.names = FALSE
)
samples <- list(
  c(1, 0, 0, 1), c(2, 0, 0, NA), c(3, 0, 0, 3),
  c(10, 10, 0, 10), c(20, 20, 0, 20), c(30, 30, 0, 30)
)
for (i in seq_along(design$column)) raw[[design$column[[i]]]] <- samples[[i]]
attr(raw, "missing_intensity_count") <- 1L
result <- process_proteomics(raw, design, analysis)

stopifnot(nrow(result$processed) == 4L, nrow(result$all) == 2L)
stopifnot(sum(result$keep) == 2L)
stopifnot(is.na(result$processed[[design$column[[2L]]]][[4L]]))
stopifnot(result$processed[["Normalized SCRaV_2"]][[4L]] == 0)
stopifnot(result$processed[[result$fc_column]][[2L]] == 0)
stopifnot(is.na(result$processed[[result$fc_column]][[3L]]))
stopifnot(is.na(result$processed[["P-value"]][[2L]]))
stopifnot(is.na(result$processed[["P-value"]][[3L]]))
stopifnot(nrow(result$case_specific) == 0L, identical(result$control_specific[["Protein accession"]], "P2"))

fake <- result
fake$all <- result$all[1L, , drop = FALSE]
fake$all[["P-value"]][[1L]] <- 0
fake$keep <- c(TRUE, FALSE, FALSE, FALSE)
plotted <- make_protein_volcano(fake, analysis, preset)
stopifnot(nrow(plotted$data) == 1L)
stopifnot(plotted$data$p_value[[1L]] == 0)
stopifnot(plotted$data$p_capped[[1L]])
stopifnot(is.finite(plotted$data$neg_log10_p[[1L]]))
cat("PASS: missing values, zero cases and P=0 plot handling\n")

case_columns <- paste("LFQ intensity Treated", 1:3)
control_columns <- paste("LFQ intensity Mock", 1:4)
split_design <- data.frame(column = c(case_columns, control_columns),
                           group = c(rep("Treated", 3), rep("Mock", 4)))
split_design <- split_design[c(1, 4, 2, 5, 3, 6, 7), ]
split_analysis <- analysis
split_analysis$case_group <- "Treated"
split_analysis$control_group <- "Mock"
split_analysis$min_nonzero_per_group <- 3L
raw_custom <- raw[, 1:4]
raw_custom[["NCBI GeneID"]] <- c("101", NA_character_, "", "104")
intensities <- rbind(c(4, 5, 0, 0, NA, 0, 0), c(0, NA, 0, 8, 9, 10, 0),
                     c(1, 2, 3, 0, 0, 1, 0), c(99, 100, 101, 1, 2, 3, 4))
colnames(intensities) <- c(case_columns, control_columns)
for (column in split_design$column) raw_custom[[column]] <- intensities[, column]
attr(raw_custom, "missing_intensity_count") <- sum(is.na(intensities))
custom <- process_proteomics(raw_custom, split_design, split_analysis)
stats <- protein_report_metrics(custom)
counts <- stats::setNames(stats$value, stats$metric)
stopifnot(
  identical(custom$case_specific[["Protein accession"]], "P1"),
  identical(custom$control_specific[["Protein accession"]], "P2"),
  identical(custom$all[["Protein accession"]], "P4"),
  identical(custom$case_specific[["NCBI GeneID"]], "101"),
  is.na(custom$case_specific[[control_columns[[2L]]]][[1L]]),
  identical(names(custom$case_specific)[6:12], c(case_columns, control_columns)),
  identical(unname(custom$specific_two), c(1L, 0L)),
  all(counts[c("case_specific_rows", "control_specific_rows", "final_up_rows", "final_down_rows")] ==
      c(1, 1, 2, 1))
)

file <- tempfile(fileext = ".xlsx")
writexl::write_xlsx(protein_differential_sheets(custom, split_design, split_analysis, stats),
                   file, na = "N/A")
overview <- readxl::read_excel(file, sheet = 1L, range = "D9:E9", col_names = FALSE)
stopifnot(identical(as.numeric(overview), c(2, 1)))
unlink(file)
cat("PASS: protein group specificity, unequal design and final directional counts\n")
