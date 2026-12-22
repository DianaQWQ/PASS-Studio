#!/usr/bin/env Rscript

if (.Platform$OS.type == "windows") {
  invisible(try(Sys.setlocale("LC_CTYPE", ""), silent = TRUE))
}

script_arg <- grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)
if (length(script_arg) != 1L) stop("Run this file with Rscript")
script_file <- normalizePath(sub("^--file=", "", script_arg), mustWork = TRUE)
project_dir <- normalizePath(file.path(dirname(script_file), ".."),
                             winslash = "/", mustWork = TRUE)
project_lib <- file.path(project_dir, ".Rlib")
if (dir.exists(project_lib)) .libPaths(c(project_lib, .libPaths()))
for (package in c("readxl", "writexl")) {
  if (!requireNamespace(package, quietly = TRUE)) {
    stop("Missing R package: ", package)
  }
}
source(file.path(project_dir, "R", "acetylation.R"), encoding = "UTF-8")

main <- function(args) {
  if (length(args) != 3L) {
    stop("Usage: Rscript scripts/run_acetyl_preprocess.R ",
         "<ace.xlsx> <pro_centered.xlsx> <new_empty_output_dir>")
  }
  input_ace <- normalizePath(args[[1L]], winslash = "/", mustWork = TRUE)
  input_protein <- normalizePath(args[[2L]], winslash = "/", mustWork = TRUE)
  run_dir <- normalizePath(args[[3L]], winslash = "/", mustWork = TRUE)
  if (!dir.exists(run_dir) || length(list.files(run_dir, all.files = TRUE,
                                               no.. = TRUE))) {
    stop("Output directory must exist and be empty: ", run_dir)
  }
  code_file <- file.path(project_dir, "R", "acetylation.R")
  tracked <- c(input_ace, input_protein, code_file, script_file)
  start_hashes <- unname(tools::md5sum(tracked))
  if (anyNA(start_hashes)) stop("Cannot hash input or code files")

  message("PROMS_PROGRESS|scripts/run_acetyl_preprocess.R|\u8bfb\u53d6\u4e59\u9170\u5316\u4f4d\u70b9\u4e0e\u77eb\u6b63\u86cb\u767d\u8868")
  ace <- read_acetyl_input(input_ace)
  protein <- read_correction_protein(input_protein)
  message("PROMS_PROGRESS|R/acetylation.R|\u6309\u57fa\u56e0\u6c47\u603b\u5e76\u8fdb\u884c\u86cb\u767d\u4e30\u5ea6\u77eb\u6b63\u4e0e\u68c0\u9a8c")
  result <- acetyl_data_frame(ace, protein)
  if (!identical(unname(tools::md5sum(tracked)), start_hashes)) {
    stop("Input or code changed while processing")
  }

  workbook <- file.path(run_dir, "ace_pro_merged.xlsx")
  csv <- file.path(run_dir, "acetyl_results.csv")
  manifest <- file.path(run_dir, "run_info.tsv")
  if (any(file.exists(c(workbook, csv, manifest)))) {
    stop("Refusing to overwrite an existing output")
  }
  message("PROMS_PROGRESS|scripts/run_acetyl_preprocess.R|\u5199\u51fa\u4e59\u9170\u5316\u77eb\u6b63\u7ed3\u679c")
  writexl::write_xlsx(acetyl_workbook_sheets(result), workbook, na = "")
  utils::write.csv(result$filtered, csv, row.names = FALSE,
                   na = "", fileEncoding = "UTF-8")
  if (!identical(unname(tools::md5sum(tracked)), start_hashes)) {
    stop("Input or code changed while writing outputs")
  }
  output_hashes <- unname(tools::md5sum(c(workbook, csv)))
  if (anyNA(output_hashes)) stop("Cannot hash output files")
  info <- c(
    status = "complete", module = "acetylation", stage = "acetyl",
    created_at = format(Sys.time(), "%Y-%m-%d %H:%M:%S %Z"),
    ace_input = input_ace, protein_input = input_protein,
    ace_md5 = start_hashes[[1L]], protein_md5 = start_hashes[[2L]],
    acetylation_code_md5 = start_hashes[[3L]], script_code_md5 = start_hashes[[4L]],
    workbook_md5 = output_hashes[[1L]], csv_md5 = output_hashes[[2L]],
    r_version = as.character(getRversion()),
    readxl_version = as.character(utils::packageVersion("readxl")),
    writexl_version = as.character(utils::packageVersion("writexl")),
    input_rows = result$n_sites, gene_rows = result$n_genes,
    matched_rows = result$matched, kept_rows = result$kept,
    removed_rows = result$n_genes - result$kept,
    up_rows = result$up_count, down_rows = result$down_count,
    statistical_method = "equal-variance two-sided t-test on log2 corrected nonzero values; raw p-values")
  utils::write.table(data.frame(key = names(info), value = unname(info)),
                     manifest, sep = "\t", quote = TRUE, row.names = FALSE,
                     fileEncoding = "UTF-8")
  cat(sprintf("ACE sites: %d; genes: %d; matched: %d; kept: %d; up: %d; down: %d\n",
              result$n_sites, result$n_genes, result$matched,
              result$kept, result$up_count, result$down_count))
  cat("Run completed: ", run_dir, "\n", sep = "")
}

main(commandArgs(trailingOnly = TRUE))
