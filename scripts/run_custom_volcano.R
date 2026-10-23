#!/usr/bin/env Rscript
script_arg <- grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)
script_file <- normalizePath(sub("^--file=", "", script_arg), mustWork = TRUE)
project_dir <- normalizePath(file.path(dirname(script_file), ".."), winslash = "/", mustWork = TRUE)
.libPaths(c(file.path(project_dir, ".Rlib"), .libPaths()))
for (file in c("config.R", "proteomics.R", "runner.R", "volcano.R", "volcano_split.R")) {
  source(file.path(project_dir, "R", file), encoding = "UTF-8")
}
main <- function() {
  options <- parse_module_args(commandArgs(trailingOnly = TRUE),
    required = c("data", "analysis", "plot"), allowed = c("data", "analysis", "plot", "runs-dir"), usage = "Custom volcano")
  paths <- vapply(options[c("data", "analysis", "plot")], normalizePath, character(1), winslash = "/", mustWork = TRUE)
  tracked <- c(paths, script_file, file.path(project_dir, "R", c("config.R", "proteomics.R", "runner.R", "volcano.R", "volcano_split.R")))
  hashes <- unname(tools::md5sum(tracked))
  input <- utils::read.csv(paths[[1L]], check.names = FALSE, fileEncoding = "UTF-8-BOM", stringsAsFactors = FALSE)
  analysis <- read_analysis_config(paths[[2L]])
  preset <- read_plot_config(paths[[3L]])
  volcano <- make_split_volcano(input, analysis, preset)
  assert_module_hashes(tracked, hashes, "Custom plot source and code")
  run_dir <- choose_module_run_dir(options[["runs-dir"]], "custom-volcano")
  copy_module_config(paths[[1L]], run_dir, "plot_input.csv", hashes[[1L]])
  copy_module_config(paths[[2L]], run_dir, "analysis.csv", hashes[[2L]])
  copy_module_config(paths[[3L]], run_dir, "plot.csv", hashes[[3L]])
  utils::write.csv(volcano$data, file.path(run_dir, "volcano_data.csv"), row.names = FALSE, na = "N/A", fileEncoding = "UTF-8")
  save_protein_volcano(volcano$plot, preset, run_dir)
  assert_module_hashes(tracked, hashes, "Custom plot source and code")
  groups <- as.character(volcano$data$group)
  write_module_manifest(run_dir,
    c("status", "module", "stage", "created_at", "plotted_rows", "plotted_up_rows", "plotted_down_rows", "r_version"),
    c("complete", "custom_volcano", "custom_volcano", format(Sys.time(), "%Y-%m-%d %H:%M:%S %Z"), nrow(volcano$data), sum(groups == "Up"), sum(groups == "Down"), as.character(getRversion())))
  cat("Run completed: ", run_dir, "\n", sep = "")
}
main()
