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
source(file.path(project_dir, "R", "runner.R"), encoding = "UTF-8")
source(file.path(project_dir, "R", "volcano.R"), encoding = "UTF-8")
source(file.path(project_dir, "R", "volcano_split.R"), encoding = "UTF-8")
source(file.path(project_dir, "R", "acetyl_volcano.R"), encoding = "UTF-8")

main <- function() {
  usage <- paste(
    "Usage: Rscript scripts/run_acetyl_volcano.R --acetyl-dir runs/acetyl-...",
    "[--plot config/plot-starter.csv] [--runs-dir runs]"
  )
  options <- parse_module_args(commandArgs(trailingOnly = TRUE),
                               required = "acetyl-dir",
                               allowed = c("acetyl-dir", "plot", "runs-dir"),
                               usage = usage)
  source_run <- read_acetyl_plot_source(options[["acetyl-dir"]])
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
  code_files <- file.path(project_dir, "R", c(
    "config.R", "runner.R", "volcano.R", "volcano_split.R",
    "acetyl_volcano.R"))
  code_files <- c(code_files, script_file)
  tracked_files <- c(source_run$tracked_files, plot_path, code_files)
  tracked_hashes <- unname(tools::md5sum(tracked_files))
  if (anyNA(tracked_hashes)) stop("Cannot hash acetyl plot input or code")

  preset <- read_plot_config(plot_path)
  volcano <- make_acetyl_volcano(source_run, preset)
  assert_module_hashes(tracked_files, tracked_hashes,
                       "Acetyl result, plot config or code")

  run_dir <- choose_module_run_dir(runs_root, "acetyl-volcano")
  plot_hash <- tracked_hashes[[length(source_run$tracked_files) + 1L]]
  copy_module_config(plot_path, run_dir, "plot.csv", plot_hash)
  data_file <- file.path(run_dir, "acetyl_volcano_data.csv")
  if (file.exists(data_file)) stop("Refusing to overwrite acetyl plot data")
  if ("NCBI GeneID" %in% names(volcano$data)) {
    volcano$data[["NCBI GeneID"]][is.na(volcano$data[["NCBI GeneID"]])] <- ""
  }
  utils::write.csv(volcano$data, data_file, row.names = FALSE,
                   na = "N/A", fileEncoding = "UTF-8")
  save_acetyl_volcano(volcano$plot, preset, run_dir)
  assert_module_hashes(tracked_files, tracked_hashes,
                       "Acetyl result, plot config or code")

  outputs <- c(
    plot_copy = file.path(run_dir, "plot.csv"),
    volcano_data = data_file,
    volcano_pdf = file.path(run_dir, "acetyl_volcano.pdf"),
    volcano_png = file.path(run_dir, "acetyl_volcano.png")
  )
  output_hashes <- unname(tools::md5sum(outputs))
  if (anyNA(output_hashes)) stop("Cannot hash acetyl volcano output files")
  groups <- as.character(volcano$data$group)
  source_metrics <- source_run$manifest[c("input_rows", "gene_rows",
                                          "matched_rows", "kept_rows",
                                          "up_rows", "down_rows")]
  if (anyNA(source_metrics)) stop("Acetyl source is missing row counts")
  if (sum(groups == "Up") != as.integer(source_metrics[["up_rows"]]) ||
      sum(groups == "Down") != as.integer(source_metrics[["down_rows"]])) {
    stop("Acetyl volcano groups differ from preprocessing result")
  }
  info <- c(
    status = "complete", module = "acetyl_volcano", stage = "acetyl_volcano",
    created_at = format(Sys.time(), "%Y-%m-%d %H:%M:%S %Z"),
    source_acetyl_dir = source_run$dir,
    source_acetyl_manifest_md5 = tracked_hashes[[1L]],
    source_acetyl_workbook_md5 = tracked_hashes[[2L]],
    source_acetyl_csv_md5 = tracked_hashes[[3L]],
    plot_md5 = plot_hash,
    config_code_md5 = tracked_hashes[[5L]],
    runner_code_md5 = tracked_hashes[[6L]],
    volcano_code_md5 = tracked_hashes[[7L]],
    volcano_split_code_md5 = tracked_hashes[[8L]],
    acetyl_volcano_code_md5 = tracked_hashes[[9L]],
    script_code_md5 = tracked_hashes[[10L]],
    r_version = as.character(getRversion()),
    ggplot2_version = module_package_version("ggplot2"),
    ggrepel_version = module_package_version("ggrepel"),
    plot_copy_md5 = output_hashes[[1L]],
    volcano_data_md5 = output_hashes[[2L]],
    volcano_pdf_md5 = output_hashes[[3L]],
    volcano_png_md5 = output_hashes[[4L]],
    source_metrics,
    plotted_rows = length(groups),
    plotted_up_rows = sum(groups == "Up"),
    plotted_down_rows = sum(groups == "Down"),
    up_fc_threshold = "1.5", down_fc_threshold = "0.667",
    p_threshold = "0.05"
  )
  write_module_manifest(run_dir, names(info), unname(info))
  cat("Run completed: ", run_dir, "\n",
      "Plotted: ", length(groups),
      "  Up: ", sum(groups == "Up"),
      "  Down: ", sum(groups == "Down"), "\n", sep = "")
}

main()
