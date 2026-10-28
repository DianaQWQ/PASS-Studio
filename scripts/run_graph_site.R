#!/usr/bin/env Rscript
if (.Platform$OS.type == "windows") {
  invisible(try(Sys.setlocale("LC_CTYPE", ""), silent = TRUE))
}
script_arg <- grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)
if (length(script_arg) != 1L) stop("Run with Rscript")
script_file <- normalizePath(sub("^--file=", "", script_arg), mustWork = TRUE)
project_dir <- normalizePath(file.path(dirname(script_file), ".."),
                             winslash = "/", mustWork = TRUE)
project_lib <- file.path(project_dir, ".Rlib")
if (dir.exists(project_lib)) .libPaths(c(project_lib, .libPaths()))
for (name in c("config.R", "runner.R", "acetylation.R", "graph_site.R")) {
  source(file.path(project_dir, "R", name), encoding = "UTF-8")
}

main <- function() {
  usage <- "Usage: Rscript run_graph_site.R --mode count|volcano --input ace.xlsx|--source-dir runs/site-count-... [--settings key-value.csv] [--runs-dir runs]"
  options <- parse_module_args(commandArgs(trailingOnly = TRUE),
                               required = "mode",
                               allowed = c("mode", "input", "source-dir",
                                           "settings", "runs-dir"), usage = usage)
  mode <- options[["mode"]]
  if (!mode %in% c("count", "volcano")) stop("Unknown site graph mode")
  runs_root <- if ("runs-dir" %in% names(options)) options[["runs-dir"]] else
    file.path(project_dir, "runs")
  code_files <- c(file.path(project_dir, "R", c("config.R", "runner.R",
                                                 "acetylation.R", "graph_site.R")),
                  script_file)
  if (mode == "count") {
    if (!"input" %in% names(options) || "source-dir" %in% names(options)) {
      stop("Site count mode requires only --input")
    }
    input <- normalizePath(options[["input"]], winslash = "/", mustWork = TRUE)
    tracked <- c(input, code_files)
    hashes <- unname(tools::md5sum(tracked))
    if (anyNA(hashes)) stop("Cannot hash site count input/code")
    result <- site_count_data(input)
    assert_module_hashes(tracked, hashes, "Site count input/code")
    run_dir <- choose_module_run_dir(runs_root, "site-count")
    csv_path <- file.path(run_dir, "site_counts.csv")
    utils::write.csv(result$data, csv_path, row.names = FALSE,
                     na = "N/A", fileEncoding = "UTF-8")
    assert_module_hashes(tracked, hashes, "Site count input/code")
    output_hash <- unname(tools::md5sum(csv_path))
    if (is.na(output_hash)) stop("Cannot hash site count output")
    keys <- c("status", "module", "stage", "created_at", "input",
              "input_md5", paste0(basename(code_files), "_md5"),
              "site_counts_md5", "input_rows", "protein_rows", "r_version")
    values <- c("complete", "graph_site", "site_count",
                format(Sys.time(), "%Y-%m-%d %H:%M:%S %Z"), input,
                hashes[[1L]], hashes[-1L], output_hash,
                result$input_rows, nrow(result$data), as.character(getRversion()))
    write_module_manifest(run_dir, keys, values)
    cat("Run completed: ", run_dir, "\n", sep = "")
    return(invisible(NULL))
  }
  if (!"source-dir" %in% names(options) || !"settings" %in% names(options) ||
      "input" %in% names(options)) {
    stop("Site volcano mode requires --source-dir and --settings")
  }
  source_run <- read_site_count_source(options[["source-dir"]])
  setting_path <- normalizePath(options[["settings"]],
                                winslash = "/", mustWork = TRUE)
  tracked <- c(source_run$tracked_files, setting_path, code_files)
  hashes <- unname(tools::md5sum(tracked))
  if (anyNA(hashes)) stop("Cannot hash site volcano source/config/code")
  settings <- site_plot_settings(setting_path)
  graph <- site_volcano_plot(source_run$data, settings)
  assert_module_hashes(tracked, hashes, "Site volcano source/config/code")
  run_dir <- choose_module_run_dir(runs_root, "site-volcano")
  copy_module_config(setting_path, run_dir, "plot.csv",
                     unname(tools::md5sum(setting_path)))
  plot_csv <- file.path(run_dir, "site_volcano_data.csv")
  utils::write.csv(graph$data, plot_csv, row.names = FALSE,
                   na = "N/A", fileEncoding = "UTF-8")
  pdf_file <- file.path(run_dir, "site_volcano.pdf")
  png_file <- file.path(run_dir, "site_volcano.png")
  paper_save(pdf_file, graph$plot, width = settings$width_in,
                  height = settings$height_in, units = "in")
  paper_save(png_file, graph$plot, width = settings$width_in,
                  height = settings$height_in, units = "in", dpi = settings$dpi)
  paper_save(file.path(run_dir,"site_volcano.svg"), graph$plot, width=settings$width_in, height=settings$height_in, units="in")
  assert_module_hashes(tracked, hashes, "Site volcano source/config/code")
  outputs <- c(file.path(run_dir, "plot.csv"), plot_csv, pdf_file, png_file)
  output_hashes <- unname(tools::md5sum(outputs))
  if (anyNA(output_hashes)) stop("Cannot hash site volcano output")
  keys <- c("status", "module", "stage", "created_at", "source_site_dir",
            "source_manifest_md5", "source_counts_md5", "settings_md5",
            paste0(basename(code_files), "_md5"),
            "plot_copy_md5", "plot_data_md5", "graph_pdf_md5", "graph_png_md5",
            "plotted_rows", "up_rows", "down_rows", "r_version")
  values <- c("complete", "graph_site", "site_volcano",
              format(Sys.time(), "%Y-%m-%d %H:%M:%S %Z"),
              source_run$dir, hashes[[1L]], hashes[[2L]], hashes[[3L]],
              utils::tail(hashes, length(code_files)), output_hashes,
              nrow(graph$data), sum(graph$data$group == "Up"),
              sum(graph$data$group == "Down"), as.character(getRversion()))
  write_module_manifest(run_dir, keys, values)
  cat("Run completed: ", run_dir, "\n", sep = "")
}

main()
