#!/usr/bin/env Rscript
if (.Platform$OS.type == "windows") {
  invisible(try(Sys.setlocale("LC_CTYPE", ""), silent = TRUE))
}
script_arg <- grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)
if (length(script_arg) != 1L) stop("Run with Rscript")
script_file <- normalizePath(sub("^--file=", "", script_arg),
                             winslash = "/", mustWork = TRUE)
project_dir <- normalizePath(file.path(dirname(script_file), ".."),
                             winslash = "/", mustWork = TRUE)
project_lib <- file.path(project_dir, ".Rlib")
if (dir.exists(project_lib)) .libPaths(c(project_lib, .libPaths()))
source(file.path(project_dir,"R","paper_style.R"), encoding="UTF-8")
source(file.path(project_dir, "R", "graph_enrichment.R"), encoding = "UTF-8")

main <- function() {
  usage <- paste("Usage: Rscript run_graph_enrichment.R --kind go|kegg",
                 "--data normalized.csv --settings key-value.csv",
                 "--output-prefix existing-run/go_bubble|kegg_bubble")
  args <- commandArgs(trailingOnly = TRUE)
  allowed <- c("kind", "data", "settings", "output-prefix")
  if (length(args) != 8L || any(!startsWith(args[seq(1L, 8L, 2L)], "--"))) {
    stop(usage)
  }
  keys <- sub("^--", "", args[seq(1L, 8L, 2L)])
  if (anyDuplicated(keys) || !setequal(keys, allowed)) stop(usage)
  options <- stats::setNames(args[seq(2L, 8L, 2L)], keys)
  if (!options[["kind"]] %in% c("go", "kegg")) stop(usage)
  data_path <- normalizePath(options[["data"]], winslash = "/", mustWork = TRUE)
  settings_path <- normalizePath(options[["settings"]], winslash = "/", mustWork = TRUE)
  prefix <- options[["output-prefix"]]
  parent <- normalizePath(dirname(prefix), winslash = "/", mustWork = TRUE)
  if (!dir.exists(parent) || !nzchar(basename(prefix)) ||
      basename(prefix) %in% c(".", "..")) stop("Invalid enrichment output prefix")
  output_prefix <- file.path(parent, basename(prefix))
  inputs <- c(data_path, settings_path)
  hashes <- unname(tools::md5sum(inputs))
  if (anyNA(hashes)) stop("Cannot verify enrichment input files")
  write_enrichment_bubble(data_path, settings_path, options[["kind"]], output_prefix)
  if (!identical(unname(tools::md5sum(inputs)), hashes)) {
    stop("Enrichment input changed during drawing")
  }
  cat("Renderer: R/ggplot2\n")
  cat("R version: ", as.character(getRversion()), "\n", sep = "")
  cat("ggplot2 version: ", as.character(utils::packageVersion("ggplot2")), "\n", sep = "")
}

main()
