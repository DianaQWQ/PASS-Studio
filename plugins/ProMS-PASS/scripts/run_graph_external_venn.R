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
for (name in c("config.R", "runner.R", "graph_external_venn.R")) {
  source(file.path(project_dir, "R", name), encoding = "UTF-8")
}

main <- function() {
  opts <- parse_module_args(
    commandArgs(trailingOnly = TRUE),
    required = c("input-a", "input-b", "settings"),
    allowed = c("input-a", "input-b", "settings", "runs-dir"),
    usage = "Usage: Rscript run_graph_external_venn.R --input-a protein.xlsx --input-b acetyl.xlsx --settings settings.csv [--runs-dir runs]")
  inputs <- vapply(opts[c("input-a", "input-b", "settings")],
                   normalizePath, character(1), winslash = "/", mustWork = TRUE)
  settings <- external_venn_settings(inputs[["settings"]])
  code <- c(file.path(project_dir, "R", c("config.R", "runner.R",
                                                "graph_external_venn.R")),
            script_file)
  tracked <- c(inputs, code)
  hashes <- unname(tools::md5sum(tracked))
  if (anyNA(hashes)) stop("Cannot hash external Venn inputs/code")
  a <- external_venn_read_set(inputs[["input-a"]], settings$sheet_a,
                              settings$header_row_a, settings$column_a)
  b <- external_venn_read_set(inputs[["input-b"]], settings$sheet_b,
                              settings$header_row_b, settings$column_b)
  if (!length(a) || !length(b)) stop("One of the Venn sets is empty")
  only_a <- setdiff(a, b)
  both <- intersect(a, b)
  only_b <- setdiff(b, a)
  data <- data.frame(accession = c(only_a, both, only_b),
                     membership = c(rep("A only", length(only_a)),
                                    rep("Both", length(both)),
                                    rep("B only", length(only_b))),
                     stringsAsFactors = FALSE)
  counts <- c(total_a = length(a), total_b = length(b),
              only_a = length(only_a), both = length(both),
              only_b = length(only_b))
  assert_module_hashes(tracked, hashes, "External Venn inputs/code")
  root <- if ("runs-dir" %in% names(opts)) opts[["runs-dir"]] else
    file.path(project_dir, "runs")
  run_dir <- choose_module_run_dir(root, "external-venn")
  copy_module_config(inputs[["settings"]], run_dir, "settings.csv",
                     unname(tools::md5sum(inputs[["settings"]])))
  detail <- file.path(run_dir, "venn_membership.csv")
  summary <- file.path(run_dir, "venn_counts.csv")
  utils::write.csv(data, detail, row.names = FALSE, fileEncoding = "UTF-8")
  utils::write.csv(data.frame(metric = names(counts), count = unname(counts)),
                   summary, row.names = FALSE, fileEncoding = "UTF-8")
  pdf <- file.path(run_dir, "external_venn.pdf")
  png <- file.path(run_dir, "external_venn.png")
  draw_external_venn(pdf, counts, settings, "pdf")
  draw_external_venn(png, counts, settings, "png")
  draw_external_venn(file.path(run_dir,"external_venn.svg"),counts,settings,"svg")
  assert_module_hashes(tracked, hashes, "External Venn inputs/code")
  output <- c(file.path(run_dir, "settings.csv"), detail, summary, pdf, png)
  out_hashes <- unname(tools::md5sum(output))
  if (anyNA(out_hashes)) stop("Cannot hash external Venn output")
  write_module_manifest(
    run_dir,
    c("status", "module", "stage", "created_at", "input_a", "input_b",
      "input_a_md5", "input_b_md5", "settings_md5",
      paste0(basename(code), "_md5"),
      "settings_copy_md5", "membership_md5", "counts_md5",
      "graph_pdf_md5", "graph_png_md5",
      names(counts), "r_version"),
    c("complete", "graph_external_venn", "external_venn",
      format(Sys.time(), "%Y-%m-%d %H:%M:%S %Z"),
      inputs[["input-a"]], inputs[["input-b"]], hashes,
      out_hashes, unname(counts), as.character(getRversion()))
  )
  cat("Run completed: ", run_dir, "\n", sep = "")
}

main()
