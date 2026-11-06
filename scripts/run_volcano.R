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
source(file.path(project_dir, "R", "runner.R"), encoding = "UTF-8")
source(file.path(project_dir, "R", "volcano.R"), encoding = "UTF-8")
source(file.path(project_dir, "R", "volcano_split.R"), encoding = "UTF-8")

main <- function() {
  usage <- paste(
    "Usage: Rscript scripts/run_volcano.R --preprocess-dir runs/preprocess-...",
    "[--plot config/plot-starter.csv] [--runs-dir runs]"
  )
  options <- parse_module_args(commandArgs(trailingOnly = TRUE),
                               required = "preprocess-dir",
                               allowed = c("preprocess-dir", "plot",
                                           "runs-dir"), usage = usage)
  preprocess <- read_preprocess_run(options[["preprocess-dir"]])
  plot_path <- normalizePath(
    if ("plot" %in% names(options)) options[["plot"]] else
      file.path(project_dir, "config", "plot-starter.csv"),
    winslash = "/", mustWork = TRUE
  )
  runs_root <- if ("runs-dir" %in% names(options)) {
    options[["runs-dir"]]
  } else {
    file.path(project_dir, "runs")
  }
  code_files <- c(
    file.path(project_dir, "R", c("config.R", "runner.R",
                                   "volcano.R", "volcano_split.R")),
    script_file
  )
  tracked_files <- c(preprocess$tracked_files, plot_path, code_files)
  tracked_hashes <- unname(tools::md5sum(tracked_files))
  if (anyNA(tracked_hashes)) stop("Cannot hash plot input or code files")
  analysis <- read_analysis_config(preprocess$analysis_path)
  preset <- read_plot_config(plot_path)
  input <- prepare_volcano_from_tables(preprocess$differential_path, preprocess$centered_path, analysis)
  volcano <- make_split_volcano(input, analysis, preset)
  assert_module_hashes(tracked_files, tracked_hashes,
                       "Preprocess result, plot config or code")

  run_dir <- choose_module_run_dir(runs_root, "volcano")
  copy_module_config(plot_path, run_dir, "plot.csv",
                     unname(tools::md5sum(plot_path)))
  if ("NCBI GeneID" %in% names(volcano$data)) {
    volcano$data[["NCBI GeneID"]][is.na(volcano$data[["NCBI GeneID"]])] <- ""
  }
  utils::write.csv(volcano$data, file.path(run_dir, "volcano_data.csv"),
                   row.names = FALSE, na = "N/A", fileEncoding = "UTF-8")
  save_protein_volcano(volcano$plot, preset, run_dir)
  assert_module_hashes(tracked_files, tracked_hashes,
                       "Preprocess result, plot config or code")

  outputs <- c(
    plot_copy = file.path(run_dir, "plot.csv"),
    volcano_data = file.path(run_dir, "volcano_data.csv"),
    volcano_pdf = file.path(run_dir, "protein_volcano.pdf"),
    volcano_png = file.path(run_dir, "protein_volcano.png")
  )
  output_hashes <- unname(tools::md5sum(outputs))
  if (anyNA(output_hashes)) stop("Cannot hash volcano output files")
  source_manifest <- utils::read.delim(
    file.path(preprocess$dir, "run_info.tsv"), check.names = FALSE,
    stringsAsFactors = FALSE, fileEncoding = "UTF-8-BOM",
    na.strings = character()
  )
  source_values <- stats::setNames(source_manifest$value, source_manifest$key)
  metrics <- c("input_rows", "kept_rows", "up_rows", "down_rows")
  if (length(setdiff(metrics, names(source_values)))) {
    stop("Preprocess manifest is missing row counts")
  }
  groups <- as.character(volcano$data$group)
  write_module_manifest(
    run_dir,
    c("status", "module", "stage", "created_at",
      "source_preprocess_dir", "source_preprocess_manifest_md5",
      "source_pro_DE_md5", "source_analysis_md5",
      "source_input", "source_input_md5",
      "plot_md5", "config_code_md5", "runner_code_md5",
      "volcano_code_md5", "volcano_split_code_md5", "script_code_md5",
      "r_version", "ggplot2_version", "ggrepel_version",
      paste0(names(outputs), "_md5"), metrics,
      "plotted_rows", "plotted_up_rows", "plotted_down_rows"),
    c("complete", "volcano", "volcano",
      format(Sys.time(), "%Y-%m-%d %H:%M:%S %Z"),
      preprocess$dir, preprocess$tracked_hashes[[1L]],
      preprocess$hashes[["pro_DE"]], preprocess$hashes[["analysis_copy"]],
      source_values[["input"]], source_values[["input_md5"]],
      tracked_hashes[[length(preprocess$tracked_files) + 1L]],
      utils::tail(tracked_hashes, length(code_files)),
      as.character(getRversion()),
      module_package_version("ggplot2"), module_package_version("ggrepel"),
      output_hashes, unname(source_values[metrics]),
      length(groups), sum(groups == "Up"), sum(groups == "Down"))
  )
  cat("Run completed: ", run_dir, "\n",
      "Plotted: ", nrow(volcano$data),
      "  Up: ", sum(groups == "Up"),
      "  Down: ", sum(groups == "Down"), "\n", sep = "")
}

main()

