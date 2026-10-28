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
  if (length(args) != 5L || !args[[1L]] %in% kinds) {
    stop("Usage: Rscript scripts/run_graph_joint.R ",
         "<nine_quadrant|gene_venn|composition|de_bar|de_venn> ",
         "<protein_preprocess_dir> <acetyl_preprocess_dir> ",
         "<settings.csv> <new_empty_output_dir>")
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
  tracked <- c(protein_de, protein_centered, acetyl_workbook,
               settings_file, code_file, script_file)
  if (!all(file.exists(tracked))) stop("Missing required input or code file")
  hashes <- unname(tools::md5sum(tracked))
  if (anyNA(hashes)) stop("Could not hash graph inputs")
  names(hashes) <- c("protein_de_md5", "protein_centered_md5",
                     "acetyl_workbook_md5", "source_settings_md5",
                     "graph_code_md5", "script_code_md5")
  settings <- read_graph_settings(settings_file)
  parsed <- graph_joint_settings(settings)
  result <- graph_joint_build(kind, protein_dir, acetyl_dir, settings)
  if (nzchar(parsed$title)) {
    result$plot <- result$plot + ggplot2::labs(title = parsed$title)
  }
  if (!is.na(parsed$width_in)) result$width <- parsed$width_in
  if (!is.na(parsed$height_in)) result$height <- parsed$height_in
  if (!identical(unname(tools::md5sum(tracked)), unname(hashes))) {
    stop("Graph input or code changed while computing")
  }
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
  if (!identical(unname(tools::md5sum(tracked)), unname(hashes))) {
    stop("Graph input or code changed while writing outputs")
  }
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
    hashes,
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
    gene_key_rule = "Exact case-sensitive trimmed Gene name; blank and NA excluded",
    correlation_method = if (kind == "nine_quadrant")
      "Pearson correlation of log2 positive FC values" else "N/A",
    label_rule = if (kind == "nine_quadrant")
      "Per quadrant and non-mid axis: P below threshold, then most extreme log2 FC; union of selected genes" else "N/A",
    r_version = as.character(getRversion()),
    readxl_version = as.character(utils::packageVersion("readxl")),
    ggplot2_version = as.character(utils::packageVersion("ggplot2")))
  if (kind == "composition") {
    acetyl_info <- graph_joint_manifest(file.path(acetyl_dir, "run_info.tsv"))
    info <- c(info,
              original_acetyl_input = acetyl_info[["ace_input"]],
              original_acetyl_md5 = acetyl_info[["ace_md5"]])
  }
  manifest <- file.path(run_dir, "run_info.tsv")
  write_graph_manifest(manifest, info)
  cat("Graph kind: ", kind, "; plotted data rows: ",
      nrow(result$data), "\n", sep = "")
  cat("Run completed: ", run_dir, "\n", sep = "")
}

main(commandArgs(trailingOnly = TRUE))
