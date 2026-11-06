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
for (package in c("readxl", "pheatmap", "gtable")) {
  if (!requireNamespace(package, quietly = TRUE)) {
    stop("Missing R package: ", package)
  }
}
source(file.path(project_dir, "R", "config.R"), encoding = "UTF-8")
source(file.path(project_dir, "R", "proteomics.R"), encoding = "UTF-8")
source(file.path(project_dir, "R", "runner.R"), encoding = "UTF-8")
source(file.path(project_dir, "R", "acetyl_volcano.R"), encoding = "UTF-8")
source(file.path(project_dir, "R", "graph_matrix.R"), encoding = "UTF-8")

main <- function() {
  usage <- paste(
    "Usage: Rscript scripts/run_graph_matrix.R",
    "--kind heatmap_six|heatmap_mean",
    "--dataset protein|acetyl --source-dir completed-preprocess-run",
    "--settings settings.csv [--runs-dir runs]")
  options <- parse_module_args(commandArgs(trailingOnly = TRUE),
                               required = c("kind", "dataset", "source-dir", "settings"),
                               allowed = c("kind", "dataset", "source-dir",
                                           "settings", "runs-dir", "input-mode"), usage = usage)
  kind <- options[["kind"]]
  dataset <- options[["dataset"]]
  custom <- "input-mode" %in% names(options) && identical(options[["input-mode"]], "custom")
  source_run <- if (custom) gm_read_custom(options[["source-dir"]]) else gm_read_source(dataset, options[["source-dir"]], kind)
  settings_path <- normalizePath(options[["settings"]],
                                 winslash = "/", mustWork = TRUE)
  settings <- gm_read_settings(settings_path, kind, dataset)
  runs_root <- if ("runs-dir" %in% names(options)) options[["runs-dir"]] else
    file.path(project_dir, "runs")

  code_files <- file.path(project_dir, "R", c(
    "config.R", "proteomics.R", "runner.R", "acetyl_volcano.R", "graph_matrix.R"))
  code_files <- c(code_files, script_file)
  tracked_files <- unique(c(source_run$tracked_files, settings_path, code_files))
  tracked_hashes <- unname(tools::md5sum(tracked_files))
  if (anyNA(tracked_hashes)) stop("Cannot hash matrix plot inputs or code")
  figure <- gm_make(source_run, settings, kind)
  assert_module_hashes(tracked_files, tracked_hashes,
                       "Matrix graph source, settings or code")

  run_dir <- choose_module_run_dir(runs_root,
                                   paste("graph", dataset, kind, sep = "-"))
  settings_hash <- unname(tools::md5sum(settings_path))
  copy_module_config(settings_path, run_dir, "settings.csv", settings_hash)
  plot_data <- file.path(run_dir, "plot_data.csv")
  if (file.exists(plot_data)) stop("Refusing to overwrite plot_data.csv")
  utils::write.csv(figure$data, plot_data, row.names = FALSE,
                   na = "N/A", fileEncoding = "UTF-8")
  gm_save(figure, settings, run_dir)
  assert_module_hashes(tracked_files, tracked_hashes,
                       "Matrix graph source, settings or code")
  output <- c(settings = file.path(run_dir, "settings.csv"),
              plot_data = plot_data,
              pdf = file.path(run_dir, "graph.pdf"),
              png = file.path(run_dir, "graph.png"))
  output_hashes <- unname(tools::md5sum(output))
  if (anyNA(output_hashes)) stop("Cannot hash matrix graph outputs")
  source_manifest <- file.path(source_run$dir, "run_info.tsv")
  info <- c(
    status = "complete", module = "graph_matrix", stage = "graph_matrix",
    created_at = format(Sys.time(), "%Y-%m-%d %H:%M:%S %Z"),
    kind = kind, dataset = dataset,
    source_dir = source_run$dir,
    source_workbook = source_run$workbook,
    source_sheet = source_run$sheet,
    source_manifest_md5 = if (custom) "" else unname(tools::md5sum(source_manifest)),
    source_workbook_md5 = unname(tools::md5sum(source_run$workbook)),
    source_rows = nrow(source_run$data),
    source_sample_columns = paste(source_run$intensity, collapse = "|"),
    plot_sample_columns = paste(source_run$normalized, collapse = "|"),
    settings_md5 = settings_hash,
    font_size = settings$font_size,
    config_code_md5 = unname(tools::md5sum(code_files[[1L]])),
    proteomics_code_md5 = unname(tools::md5sum(code_files[[2L]])),
    runner_code_md5 = unname(tools::md5sum(code_files[[3L]])),
    acetyl_verifier_code_md5 = unname(tools::md5sum(code_files[[4L]])),
    graph_code_md5 = unname(tools::md5sum(code_files[[5L]])),
    script_code_md5 = unname(tools::md5sum(code_files[[6L]])),
    r_version = as.character(getRversion()),
    readxl_version = module_package_version("readxl"),
    pheatmap_version = module_package_version("pheatmap"),
    settings_copy_md5 = output_hashes[[1L]],
    plot_data_md5 = output_hashes[[2L]],
    graph_pdf_md5 = output_hashes[[3L]],
    graph_png_md5 = output_hashes[[4L]],
    plotted_rows = nrow(figure$data),
    features_used = figure$features,
    features_dropped_after_selection = figure$dropped,
    case_group = source_run$case, control_group = source_run$control,
    up_fc_threshold = source_run$thresholds[["up"]],
    down_fc_threshold = source_run$thresholds[["down"]],
    p_threshold = source_run$thresholds[["p"]])
  write_module_manifest(run_dir, names(info), unname(info))
  cat("Run completed: ", run_dir, "\n",
      "Graph: ", dataset, "/", kind,
      "  Data rows: ", nrow(figure$data),
      "  Features: ", figure$features, "\n", sep = "")
}

main()
