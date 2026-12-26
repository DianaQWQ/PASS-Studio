#!/usr/bin/env Rscript

# Windows R can inherit LC_CTYPE=C.UTF-8, which breaks Chinese input paths.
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
source(file.path(project_dir, "R", "volcano.R"), encoding = "UTF-8")

usage <- function() {
  cat("Usage: Rscript scripts/run_proteomics.R --input pro.xlsx",
      "[--design config/sample-design.csv]",
      "[--analysis config/analysis-defaults.csv]",
      "[--plot config/plot-starter.csv]",
      "[--runs-dir runs]\n")
}

parse_args <- function(args) {
  if (length(args) == 1L && args[[1L]] == "--help") {
    usage()
    quit(save = "no", status = 0L)
  }
  if (!length(args) || length(args) %% 2L != 0L) {
    usage()
    stop("Arguments must be --name value pairs")
  }
  keys <- args[seq.int(1L, length(args), by = 2L)]
  if (any(!grepl("^--[a-z-]+$", keys))) stop("Invalid option name")
  keys <- sub("^--", "", keys)
  allowed <- c("input", "design", "analysis", "plot", "runs-dir")
  if (anyDuplicated(keys) || any(!keys %in% allowed)) {
    stop("Unknown or repeated option")
  }
  options <- stats::setNames(args[seq.int(2L, length(args), by = 2L)], keys)
  if (!"input" %in% names(options) || !nzchar(options[["input"]])) {
    stop("--input is required")
  }
  options
}

choose_run_dir <- function(root) {
  allocated <- Sys.getenv("PROMS_PASS_RUN_DIR", "")
  if (nzchar(allocated)) {
    if (!dir.exists(allocated) || length(list.files(allocated, all.files = TRUE, no.. = TRUE))) {
      stop("Allocated output directory is missing or not empty: ", allocated)
    }
    return(normalizePath(allocated, winslash = "/", mustWork = TRUE))
  }

  if (!dir.exists(root)) {
    if (!dir.create(root, recursive = TRUE)) stop("Cannot create runs directory: ", root)
  }
  stamp <- format(Sys.time(), "%Y%m%d-%H%M%S")
  for (attempt in seq_len(100L)) {
    name <- sprintf("protein-%s-%d-%03d", stamp, Sys.getpid(), attempt)
    path <- file.path(root, name)
    if (dir.create(path, showWarnings = FALSE)) return(path)
  }
  stop("Cannot create a unique run directory")
}

copy_config <- function(path, run_dir, name) {
  destination <- file.path(run_dir, name)
  if (!file.copy(path, destination, overwrite = FALSE)) {
    stop("Cannot record config file: ", path)
  }
}

package_version <- function(name) {
  version <- utils::packageDescription(name)$Version
  if (is.null(version)) return("unknown")
  as.character(version)
}

main <- function() {
  options <- parse_args(commandArgs(trailingOnly = TRUE))
  option_path <- function(name, default) {
    value <- if (name %in% names(options)) options[[name]] else default
    normalizePath(value, winslash = "/", mustWork = TRUE)
  }
  input <- option_path("input", NULL)
  design_path <- option_path(
    "design", file.path(project_dir, "config", "sample-design.csv"))
  analysis_path <- option_path(
    "analysis", file.path(project_dir, "config", "analysis-defaults.csv"))
  plot_path <- option_path(
    "plot", file.path(project_dir, "config", "plot-starter.csv"))
  runs_root <- if ("runs-dir" %in% names(options)) {
    options[["runs-dir"]]
  } else {
    file.path(project_dir, "runs")
  }

  tracked_files <- c(input, design_path, analysis_path, plot_path)
  tracked_hashes <- unname(tools::md5sum(tracked_files))
  if (anyNA(tracked_hashes)) stop("Cannot hash input or config files")
  code_files <- c(file.path(project_dir, "R", "config.R"),
                  file.path(project_dir, "R", "proteomics.R"),
                  file.path(project_dir, "R", "protein_report.R"),
                  file.path(project_dir, "R", "volcano.R"),
                  script_file)
  code_hashes <- unname(tools::md5sum(code_files))

  for (package in c("readxl", "writexl", "ggplot2", "ggrepel")) {
    if (!requireNamespace(package, quietly = TRUE)) {
      stop("Missing R package: ", package)
    }
  }
  analysis <- read_analysis_config(analysis_path)
  design <- read_sample_design(design_path, analysis)
  preset <- read_plot_config(plot_path)
  raw <- read_protein_input(input, design)
  result <- process_proteomics(raw, design, analysis)
  metrics <- protein_report_metrics(result)
  volcano <- make_protein_volcano(result, analysis, preset)
  if (!identical(unname(tools::md5sum(tracked_files)), tracked_hashes) ||
      !identical(unname(tools::md5sum(code_files)), code_hashes)) {
    stop("Input, config or code changed during analysis; please rerun")
  }

  run_dir <- choose_run_dir(runs_root)
  copy_config(design_path, run_dir, "sample-design.csv")
  copy_config(analysis_path, run_dir, "analysis.csv")
  copy_config(plot_path, run_dir, "plot.csv")
  config_copies <- file.path(run_dir,
                             c("sample-design.csv", "analysis.csv", "plot.csv"))
  if (!identical(unname(tools::md5sum(config_copies)), tracked_hashes[-1L])) {
    stop("Copied config files differ from the analysis input")
  }

  writexl::write_xlsx(
    protein_workbook_sheets(list(Summary = result$summary,
         Normalized_FC_Pval = result$processed)),
    file.path(run_dir, "pro_centered.xlsx"), na = "N/A")
  writexl::write_xlsx(
    protein_differential_sheets(result, design, analysis, metrics),
    file.path(run_dir, "pro_DE.xlsx"), na = "N/A")
  utils::write.csv(volcano$data, file.path(run_dir, "volcano_data.csv"),
                   row.names = FALSE, na = "N/A", fileEncoding = "UTF-8")
  save_protein_volcano(volcano$plot, preset, run_dir)

  if (!identical(unname(tools::md5sum(tracked_files)), tracked_hashes) ||
      !identical(unname(tools::md5sum(code_files)), code_hashes)) {
    stop("Input, config or code changed during export; run is incomplete")
  }
  manifest <- data.frame(
    key = c("status", "created_at", "input", "input_md5",
            "design_md5", "analysis_md5", "plot_md5",
            "config_code_md5", "proteomics_code_md5", "protein_report_code_md5",
            "volcano_code_md5", "runner_code_md5",
            "r_version", "readxl_version", "writexl_version",
            "ggplot2_version", "ggrepel_version",
            metrics$metric),
    value = c("complete", format(Sys.time(), "%Y-%m-%d %H:%M:%S %Z"),
              input, tracked_hashes, code_hashes,
              as.character(getRversion()), package_version("readxl"),
              package_version("writexl"), package_version("ggplot2"),
              package_version("ggrepel"),
              as.character(metrics$value)),
    stringsAsFactors = FALSE)
  utils::write.table(manifest, file.path(run_dir, "run_info.tsv"),
                     sep = "\t", quote = TRUE, row.names = FALSE,
                     fileEncoding = "UTF-8")
  cat("Run completed: ", normalizePath(run_dir, winslash = "/"), "\n",
      "Kept: ", sum(result$keep),
      "  Up: ", sum(result$up_index),
      "  Down: ", sum(result$down_index), "\n", sep = "")
}

main()
