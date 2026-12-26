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

source(file.path(project_dir, "R", "config.R"), encoding = "UTF-8")
source(file.path(project_dir, "R", "proteomics.R"), encoding = "UTF-8")
source(file.path(project_dir, "R", "protein_report.R"), encoding = "UTF-8")
source(file.path(project_dir, "R", "runner.R"), encoding = "UTF-8")

main <- function() {
  usage <- paste(
    "Usage: Rscript scripts/run_preprocess.R --input pro.xlsx",
    "[--design config/sample-design.csv]",
    "[--analysis config/analysis-defaults.csv] [--runs-dir runs]"
  )
  options <- parse_module_args(commandArgs(trailingOnly = TRUE),
                               required = "input",
                               allowed = c("input", "design", "analysis",
                                           "runs-dir"), usage = usage)
  option_path <- function(name, default) {
    value <- if (name %in% names(options)) options[[name]] else default
    normalizePath(value, winslash = "/", mustWork = TRUE)
  }
  input <- option_path("input", NULL)
  design_path <- option_path(
    "design", file.path(project_dir, "config", "sample-design.csv"))
  analysis_path <- option_path(
    "analysis", file.path(project_dir, "config", "analysis-defaults.csv"))
  runs_root <- if ("runs-dir" %in% names(options)) {
    options[["runs-dir"]]
  } else {
    file.path(project_dir, "runs")
  }

  tracked_files <- c(
    input, design_path, analysis_path,
    file.path(project_dir, "R", c("config.R", "proteomics.R",
                                   "protein_report.R", "runner.R")),
    script_file
  )
  tracked_hashes <- unname(tools::md5sum(tracked_files))
  if (anyNA(tracked_hashes)) stop("Cannot hash input, config, or code files")
  for (package in c("readxl", "writexl")) {
    if (!requireNamespace(package, quietly = TRUE)) {
      stop("Missing R package: ", package)
    }
  }

  message("PROMS_PROGRESS|scripts/run_preprocess.R|\u8bfb\u53d6\u914d\u7f6e\u548c\u5de5\u4f5c\u7c3f")
  analysis <- read_analysis_config(analysis_path)
  design <- read_sample_design(design_path, analysis)
  raw <- read_protein_input(input, design)
  result <- process_proteomics(raw, design, analysis)
  metrics <- protein_report_metrics(result)
  assert_module_hashes(tracked_files, tracked_hashes, "Input, config or code")

  run_dir <- choose_module_run_dir(runs_root, "preprocess")
  copy_module_config(design_path, run_dir, "sample-design.csv", tracked_hashes[[2L]])
  copy_module_config(analysis_path, run_dir, "analysis.csv", tracked_hashes[[3L]])
  message("PROMS_PROGRESS|scripts/run_preprocess.R|\u5199\u51fa\u9884\u5904\u7406 Excel \u7ed3\u679c")
  writexl::write_xlsx(
    protein_workbook_sheets(list(Summary = result$summary,
         Normalized_FC_Pval = result$processed)),
    file.path(run_dir, "pro_centered.xlsx"), na = "N/A")
  message("PROMS_PROGRESS|scripts/run_preprocess.R|\u5199\u51fa\u9884\u5904\u7406 Excel \u7ed3\u679c")
  writexl::write_xlsx(
    protein_differential_sheets(result, design, analysis, metrics),
    file.path(run_dir, "pro_DE.xlsx"), na = "N/A")

  assert_module_hashes(tracked_files, tracked_hashes, "Input, config or code")
  outputs <- c(
    analysis_copy = file.path(run_dir, "analysis.csv"),
    pro_centered = file.path(run_dir, "pro_centered.xlsx"),
    pro_DE = file.path(run_dir, "pro_DE.xlsx")
  )
  output_hashes <- unname(tools::md5sum(outputs))
  if (anyNA(output_hashes)) stop("Cannot hash preprocess output files")
  write_module_manifest(
    run_dir,
    c("status", "module", "stage", "created_at", "input",
      "input_md5", "design_md5", "analysis_md5",
      "config_code_md5", "proteomics_code_md5", "protein_report_code_md5", "runner_code_md5",
      "script_code_md5",
      "r_version", "readxl_version", "writexl_version",
      paste0(names(outputs), "_md5"), metrics$metric),
    c("complete", "preprocess", "preprocess",
      format(Sys.time(), "%Y-%m-%d %H:%M:%S %Z"), input,
      tracked_hashes,
      as.character(getRversion()), module_package_version("readxl"),
      module_package_version("writexl"), output_hashes,
      as.character(metrics$value))
  )
  cat("Run completed: ", run_dir, "\n",
      "Kept: ", sum(result$keep),
      "  Up: ", sum(result$up_index),
      "  Down: ", sum(result$down_index), "\n", sep = "")
}

main()
