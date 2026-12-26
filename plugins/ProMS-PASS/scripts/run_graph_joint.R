#!/usr/bin/env Rscript

if (.Platform$OS.type == "windows") {
  invisible(try(Sys.setlocale("LC_CTYPE", ""), silent = TRUE))
}
script_arg <- grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)
if (length(script_arg) != 1L) stop("Run this file with Rscript")
script_file <- normalizePath(sub("^--file=", "", script_arg),
                             winslash = "/", mustWork = TRUE)
project_dir <- normalizePath(file.path(dirname(script_file), ".."),
                             winslash = "/", mustWork = TRUE)
project_lib <- file.path(project_dir, ".Rlib")
if (dir.exists(project_lib)) .libPaths(c(project_lib, .libPaths()))
for (package in c("readxl", "ggplot2")) {
  if (!requireNamespace(package, quietly = TRUE)) {
    stop("Missing R package: ", package)
  }
}
code_file <- file.path(project_dir, "R", "graph_joint.R")
source(file.path(project_dir, "R", "config.R"), encoding = "UTF-8")
source(code_file, encoding = "UTF-8")

read_graph_settings <- function(path) {
  data <- utils::read.csv(path, stringsAsFactors = FALSE,
                          check.names = FALSE, fileEncoding = "UTF-8-BOM")
  if (!identical(names(data), c("key", "value")) ||
      anyNA(data$key) || anyDuplicated(data$key) ||
      any(!nzchar(trimws(data$key)))) {
    stop("Graph settings must have unique key,value rows")
  }
  stats::setNames(as.character(data$value), as.character(data$key))
}

write_graph_manifest <- function(path, info) {
  if (file.exists(path)) stop("Refusing to overwrite run_info.tsv")
  if (is.null(names(info)) || anyNA(names(info)) ||
      any(!nzchar(names(info))) || anyDuplicated(names(info))) {
    stop("Graph manifest needs unique, nonempty keys")
  }
  utils::write.table(
    data.frame(key = names(info), value = unname(as.character(info)),
               stringsAsFactors = FALSE),
    path, sep = "\t", quote = TRUE, row.names = FALSE,
    fileEncoding = "UTF-8")
}

main <- function(args) {
  kinds <- c("nine_quadrant", "gene_venn", "composition", "de_bar", "de_venn")
  if (!length(args) || !args[[1L]] %in% kinds ||
      !(length(args) == 5L || (length(args) == 6L && args[[1L]] == "composition"))) {
    stop("Usage: Rscript scripts/run_graph_joint.R ",
         "<nine_quadrant|gene_venn|composition|de_bar|de_venn> ",
         "<protein_preprocess_dir> <acetyl_preprocess_dir> ",
         "<settings.csv> <new_empty_output_dir> [composition_site_file]")
  }
  kind <- args[[1L]]
  protein_dir <- normalizePath(args[[2L]], winslash = "/", mustWork = TRUE)
  acetyl_dir <- normalizePath(args[[3L]], winslash = "/", mustWork = TRUE)
  settings_file <- normalizePath(args[[4L]], winslash = "/", mustWork = TRUE)
  run_dir <- normalizePath(args[[5L]], winslash = "/", mustWork = TRUE)
  if (length(list.files(run_dir, all.files = TRUE, no.. = TRUE))) {
    stop("Output directory must be empty: ", run_dir)
  }
  protein_de <- file.path(protein_dir, "pro_DE.xlsx")
  protein_centered <- file.path(protein_dir, "pro_centered.xlsx")
  acetyl_workbook <- file.path(acetyl_dir, "ace_pro_merged.xlsx")
  settings <- read_graph_settings(settings_file)
  parsed <- graph_joint_settings(settings)
  site_file <- if (length(args) == 6L) normalizePath(args[[6L]], winslash = "/", mustWork = TRUE) else file.path(acetyl_dir, "ace.xlsx")
  result <- graph_joint_build(kind, protein_dir, acetyl_dir, settings, site_file)
  if (nzchar(parsed$title)) {
    result$plot <- result$plot + ggplot2::labs(title = parsed$title)
  }
  if (!is.na(parsed$width_in)) result$width <- parsed$width_in
  if (!is.na(parsed$height_in)) result$height <- parsed$height_in
  outputs <- c(
    png = file.path(run_dir, "graph.png"),
    pdf = file.path(run_dir, "graph.pdf"),
    data = file.path(run_dir, "plot_data.csv"),
    summary = file.path(run_dir, "summary.csv"),
    settings = file.path(run_dir, "settings.csv"))
  if (any(file.exists(outputs))) stop("Refusing to overwrite graph output")
  utils::write.csv(result$data, outputs[["data"]], row.names = FALSE,
                   na = "", fileEncoding = "UTF-8")
  utils::write.csv(result$summary, outputs[["summary"]],
                   row.names = FALSE, na = "", fileEncoding = "UTF-8")
  if (!file.copy(settings_file, outputs[["settings"]], overwrite = FALSE)) {
    stop("Could not snapshot graph settings")
  }
  paper_save(outputs[["png"]], result$plot, width = result$width,
                  height = result$height, units = "in", dpi = parsed$dpi,
                  bg = "white", limitsize = FALSE)
  paper_save(outputs[["pdf"]], result$plot,
                  device = grDevices::cairo_pdf, width = result$width,
                  height = result$height, units = "in", bg = "white",
                  limitsize = FALSE)
  paper_save(file.path(run_dir,"graph.svg"),result$plot,width=result$width,height=result$height,units="in",limitsize=FALSE)
  output_hashes <- unname(tools::md5sum(outputs))
  if (anyNA(output_hashes)) stop("Could not hash graph outputs")
  names(output_hashes) <- c("png_md5", "pdf_md5", "data_md5",
                            "summary_md5", "settings_copy_md5")
  info <- c(
    status = "complete", module = "graph_joint", stage = "graph_joint",
    kind = kind,
    created_at = format(Sys.time(), "%Y-%m-%d %H:%M:%S %Z"),
    protein_preprocess_dir = protein_dir,
    acetyl_preprocess_dir = acetyl_dir,
    protein_de = protein_de,
    protein_centered = protein_centered,
    acetyl_workbook = acetyl_workbook,
    output_hashes,
    up_fc = parsed$up_fc,
    down_fc = parsed$down_fc,
    p_threshold = parsed$p_threshold,
    label_count = parsed$label_count,
    font_size = parsed$font_size,
    title = if (nzchar(parsed$title)) parsed$title else "default",
    width_in = result$width, height_in = result$height, dpi = parsed$dpi,
    representative_protein_rule =
      "Within pro_DE/All, one protein per exact trimmed gene; maximum sum of six raw LFQ intensities; first row wins ties",
    de_inclusion_rule = if (kind %in% c("de_bar", "de_venn"))
      "Conventional DE prioritized per gene; non-DE or absent genes incorporate group-specific sheets and acetyl uncorrected supplemental FC/P when present" else "N/A",
    gene_key_rule = "Exact case-sensitive trimmed Gene name; blank and NA excluded",
    correlation_method = if (kind == "nine_quadrant")
      "Pearson correlation of log2 positive FC values" else "N/A",
    label_rule = if (kind == "nine_quadrant")
      "Per quadrant and non-mid axis: P below threshold, then most extreme log2 FC; union of selected genes" else "N/A",
    r_version = as.character(getRversion()),
    readxl_version = as.character(utils::packageVersion("readxl")),
    ggplot2_version = as.character(utils::packageVersion("ggplot2")))
  if (kind == "composition") {
    info <- c(info, ace_input = site_file, ace_md5 = unname(tools::md5sum(site_file)))
  }
  manifest <- file.path(run_dir, "run_info.tsv")
  write_graph_manifest(manifest, info)
  cat("Graph kind: ", kind, "; plotted data rows: ",
      nrow(result$data), "\n", sep = "")
  cat("Run completed: ", run_dir, "\n", sep = "")
}

main(commandArgs(trailingOnly = TRUE))
