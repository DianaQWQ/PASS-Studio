#!/usr/bin/env Rscript
# PCA, RSD and Pearson are handled by Python; R handles heatmaps.
script_arg <- grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)
stopifnot(length(script_arg) == 1L)
script_file <- normalizePath(sub("^--file=", "", script_arg), mustWork = TRUE)
project <- normalizePath(file.path(dirname(script_file), ".."), winslash = "/")
if (.Platform$OS.type == "windows") {
  invisible(try(Sys.setlocale("LC_CTYPE", ""), silent = TRUE))
}
source(file.path(project, "R", "graph_matrix.R"), encoding = "UTF-8")

rejects <- function(expression) {
  inherits(tryCatch(force(expression), error = identity), "error")
}
stopifnot(
  identical(gm_kinds, c("heatmap_six", "heatmap_mean")),
  !exists("gm_pearson", mode = "function"),
  rejects(gm_make(list(), list(), "pca")),
  rejects(gm_make(list(), list(), "rsd")),
  rejects(gm_make(list(), list(), "pearson")),
  rejects(gm_read_source("protein", tempdir(), "pca")),
  rejects(gm_read_source("protein", tempdir(), "rsd")),
  rejects(gm_read_source("protein", tempdir(), "pearson"))
)

settings_file <- tempfile(fileext = ".csv")
writeLines("key,value", settings_file)
six <- gm_read_settings(settings_file, "heatmap_six", "protein")
mean <- gm_read_settings(settings_file, "heatmap_mean", "acetyl")
stopifnot(
  identical(six$title, "Proteome — Differential six-sample heatmap"),
  identical(six$width, 22),
  identical(six$height, 6),
  identical(mean$title, "Acetylome — Differential group-mean heatmap"),
  identical(mean$width, 22),
  identical(mean$height, 6.5),
  rejects(gm_read_settings(settings_file, "pca", "protein")),
  rejects(gm_read_settings(settings_file, "rsd", "protein")),
  rejects(gm_read_settings(settings_file, "pearson", "protein"))
)
unlink(settings_file)
cat("R matrix runner excludes PCA, RSD and Pearson; both heatmap settings remain available\n")
