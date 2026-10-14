#!/usr/bin/env Rscript
script_arg <- grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)
stopifnot(length(script_arg) == 1L)
script_file <- normalizePath(sub("^--file=", "", script_arg), mustWork = TRUE)
project <- normalizePath(file.path(dirname(script_file), ".."), winslash = "/")
.libPaths(c(file.path(project, ".Rlib"), .libPaths()))
source(file.path(project, "R", "config.R"), encoding = "UTF-8")
source(file.path(project, "R", "proteomics.R"), encoding = "UTF-8")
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