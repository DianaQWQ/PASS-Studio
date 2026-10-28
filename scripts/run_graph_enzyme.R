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
for (name in c("config.R", "runner.R", "graph_enzyme.R")) {
  source(file.path(project_dir, "R", name), encoding = "UTF-8")
}

main <- function() {
  opts <- parse_module_args(commandArgs(trailingOnly = TRUE),
                            required = c("kind", "input", "settings"),
                            allowed = c("kind", "input", "settings", "runs-dir"),
                            usage = "Usage: Rscript run_graph_enzyme.R --kind coverage|scatter_protein|scatter_acetyl --input file --settings settings.csv [--runs-dir runs]")
  kind <- opts[["kind"]]
  if (!kind %in% c("coverage", "scatter_protein", "scatter_acetyl")) {
    stop("Unknown enzyme graph kind")
  }
  input <- normalizePath(opts[["input"]], winslash = "/", mustWork = TRUE)
  setting_path <- normalizePath(opts[["settings"]],
                                winslash = "/", mustWork = TRUE)
  if (kind == "coverage" && !grepl("\\.csv$", input, ignore.case = TRUE)) {
    stop("Coverage input must be a CSV")
  }
  if (kind != "coverage" && !grepl("\\.xlsx$", input, ignore.case = TRUE)) {
    stop("Enzyme scatter input must be an Excel workbook")
  }
  settings <- read_key_value_config(setting_path,
                                    c("title", "up_fc", "down_fc",
                                      "p_threshold", "width_in", "height_in", "dpi"))
  up <- config_number(settings, "up_fc", lower = 1)
  down <- config_number(settings, "down_fc", lower = 0, upper = 1,
                        inclusive_upper = FALSE)
  p <- config_number(settings, "p_threshold", lower = 0, upper = 1,
                     inclusive_upper = FALSE)
  width <- config_number(settings, "width_in", lower = 2, upper = 30)
  height <- config_number(settings, "height_in", lower = 2, upper = 30)
  dpi <- config_number(settings, "dpi", lower = 72, upper = 1200,
                       inclusive_lower = TRUE)
  font_size <- config_font_size(settings)
  code <- c(file.path(project_dir, "R", c("config.R", "runner.R",
                                                "graph_enzyme.R")), script_file)
  tracked <- c(input, setting_path, code)
  hashes <- unname(tools::md5sum(tracked))
  if (anyNA(hashes)) stop("Cannot hash enzyme graph input/config/code")
  tab <- if (kind == "coverage") read_enzyme_coverage(input) else
    read_enzyme_points(input, kind)
  graph <- enzyme_graph(tab, kind, settings[["title"]], up, down, p,
                        font_size)
  assert_module_hashes(tracked, hashes, "Enzyme graph input/config/code")
  root <- if ("runs-dir" %in% names(opts)) opts[["runs-dir"]] else
    file.path(project_dir, "runs")
  run_dir <- choose_module_run_dir(root, "enzyme")
  copy_module_config(setting_path, run_dir, "settings.csv",
                     unname(tools::md5sum(setting_path)))
  data_path <- file.path(run_dir, "plot_data.csv")
  utils::write.csv(tab, data_path, row.names = FALSE,
                   na = "N/A", fileEncoding = "UTF-8")
  pdf <- file.path(run_dir, "enzyme_graph.pdf")
  png <- file.path(run_dir, "enzyme_graph.png")
  paper_save(pdf, graph, width = width, height = height, units = "in")
  paper_save(png, graph, width = width, height = height,
                  units = "in", dpi = dpi)
  paper_save(file.path(run_dir,"enzyme_graph.svg"), graph, width=width, height=height, units="in")
  assert_module_hashes(tracked, hashes, "Enzyme graph input/config/code")
  outputs <- c(file.path(run_dir, "settings.csv"), data_path, pdf, png)
  output_hashes <- unname(tools::md5sum(outputs))
  if (anyNA(output_hashes)) stop("Cannot hash enzyme graph output")
  write_module_manifest(
    run_dir,
    c("status", "module", "stage", "kind", "created_at", "input",
      "input_md5", "settings_md5", paste0(basename(code), "_md5"),
      "settings_copy_md5", "plot_data_md5", "graph_pdf_md5",
      "graph_png_md5", "plotted_rows", "r_version"),
    c("complete", "graph_enzyme", "enzyme_graph", kind,
      format(Sys.time(), "%Y-%m-%d %H:%M:%S %Z"), input,
      hashes, output_hashes, nrow(tab), as.character(getRversion()))
  )
  cat("Run completed: ", run_dir, "\n", sep = "")
}

main()
