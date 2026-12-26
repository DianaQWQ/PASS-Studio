#!/usr/bin/env Rscript
# Every R plot family accepts one font-size setting; old settings retain style.
if (.Platform$OS.type == "windows") {
  invisible(try(Sys.setlocale("LC_CTYPE", ""), silent = TRUE))
}
for (file in c("config.R", "volcano.R", "acetyl_volcano.R", "graph_matrix.R",
               "graph_external_venn.R", "graph_site.R",
               "graph_enzyme.R", "graph_joint.R")) {
  source(file.path("R", file), encoding = "UTF-8")
}
rejects <- function(expr) inherits(tryCatch(force(expr), error = identity), "error")
write_settings <- function(lines) {
  path <- tempfile(fileext = ".csv")
  writeLines(c("key,value", lines), path, useBytes = TRUE)
  path
}

stopifnot(config_font_size(c(title = "old")) == 11,
          config_font_size(c(font_size = "18")) == 18,
          rejects(config_font_size(c(font_size = "5"))),
          rejects(config_font_size(c(font_size = "37"))))

starter <- readLines(file.path("config", "plot-starter.csv"), warn = FALSE)
starter <- starter[!grepl("^font_size,", starter)]
plot_path <- tempfile(fileext = ".csv")
writeLines(c(starter, "font_size,18"), plot_path, useBytes = TRUE)
preset <- read_plot_config(plot_path)
stopifnot(preset$font_size == 18)
protein <- list(all = data.frame(
  "Protein accession" = "P1", "Gene name" = "G1",
  "FC" = 2, "P-value" = 0.01, check.names = FALSE),
  fc_column = "FC", keep = TRUE)
protein_plot <- make_protein_volcano(
  protein, list(up_fc = 1.5, down_fc = 0.667, p_threshold = 0.05), preset)
stopifnot(protein_plot$plot$theme$text$size == 18)
acetyl <- list(data = data.frame(
  "ACE protein accession" = "A1", "Gene name" = "G1",
  "Correction protein accession" = "P1", "FC (Corrected)" = 2,
  "P-value (Corrected)" = 0.01, check.names = FALSE))
acetyl_plot <- make_acetyl_volcano(acetyl, preset)
stopifnot(acetyl_plot$plot$theme$text$size == 18)

matrix_path <- write_settings(c("font_size,18", "top_n,5"))
matrix_settings <- gm_read_settings(matrix_path, "heatmap_six", "protein")
stopifnot(matrix_settings$font_size == 18)
small <- data.frame(FC = c(2.4, 1.8, 0.5), P = c(0.01, 0.02, 0.01))
samples <- c("Case_1", "Case_2", "Case_3", "Control_1", "Control_2",
             "Control_3")
for (i in seq_along(samples)) {
  small[[samples[[i]]]] <- c(i, 1.1 * i, 7 - i)
}
matrix_source <- list(
  data = small, ids = c("P1", "P2", "P3"), genes = paste0("Long_label_", 1:3),
  samples = samples, groups = c(rep("Case", 3), rep("Control", 3)),
  case = "Case", control = "Control", normalized = samples,
  fc_col = "FC", p_col = "P",
  thresholds = c(up = 1.5, down = 0.667, p = 0.05))
heatmap <- gm_heatmap(matrix_source, matrix_settings, "heatmap_six")
mean_heatmap <- gm_heatmap(matrix_source, matrix_settings, "heatmap_mean")
for (figure in list(heatmap, mean_heatmap)) {
  layout <- figure$gtable$layout
  columns <- which(layout$name == "col_names")
  annotation <- which(layout$name == "up_down_annotation")
  stopifnot(length(annotation) == 1L, layout$t[annotation] > layout$b[columns],
            layout$l[annotation] == layout$l[columns], layout$r[annotation] == layout$r[columns])
  displayed <- figure$gtable$grobs[[columns]]$label
  markers <- figure$data$regulation[match(displayed, figure$data$plot_label)]
  strip <- figure$gtable$grobs[[annotation]]$children
  stopifnot(identical(markers, c("Down", "Up", "Up")),
            identical(strip[[1L]]$gp$fill, c("#009E73", "#E69F00", "#E69F00")),
            identical(strip[[2L]]$label, rle(markers)$values))
}
grDevices::pdf(NULL, width = 11, height = 4.2)
tryCatch({
  height <- grid::convertHeight(sum(heatmap$gtable$heights), "inches", valueOnly = TRUE)
  stopifnot(height < 4.2)
}, finally = grDevices::dev.off())
heatmap_dir <- tempfile(pattern = "font-heatmap-")
dir.create(heatmap_dir)
gm_save(heatmap, matrix_settings, heatmap_dir)
stopifnot(file.exists(file.path(heatmap_dir, "graph.pdf")),
          file.exists(file.path(heatmap_dir, "graph.png")))
writeLines(c("key,value", "font_size,37"), matrix_path)
stopifnot(rejects(gm_read_settings(matrix_path, "heatmap_six", "protein")))

joint_settings <- graph_joint_settings(c(font_size = "18"))
stopifnot(joint_settings$font_size == 18,
          graph_joint_settings(character())$font_size == 11,
          rejects(graph_joint_settings(c(font_size = "5"))))
venn <- graph_joint_venn_plot(
  data.frame(panel = "test", pro_total = 4L, ace_total = 3L, overlap = 2L),
  "test", joint_settings$font_size)
stopifnot(venn$theme$text$size == 18,
          venn$layers[[2L]]$aes_params$size == 4.8 * 18 / 11)

site_path <- write_settings(c(
  "title,Site plot", "fc_threshold,1.5", "p_threshold,0.05",
  "label_top_each,2", "width_in,5", "height_in,5", "dpi,300",
  "font_size,18"))
stopifnot(site_plot_settings(site_path)$font_size == 18)

external_path <- write_settings(c(
  "sheet_a,Sheet1", "sheet_b,Sheet1", "header_row_a,1",
  "header_row_b,1", "column_a,Accession", "column_b,Accession",
  "label_a,A", "label_b,B", "title,Overlap", "dpi,300",
  "font_size,18"))
stopifnot(external_venn_settings(external_path)$font_size == 18)

coverage <- data.frame(class = "Writer", family = "A", detected = 4L)
enzyme <- enzyme_graph(coverage, "coverage", "test", 1.5, 0.667, 0.05, 18)
stopifnot(enzyme$theme$text$size == 18,
          isTRUE(all.equal(enzyme$layers[[2L]]$aes_params$size * ggplot2::.pt, 18)))

cat("All R graph families accept font_size; defaults and bounds passed\n")
cat("Both differential heatmaps label Up and Down below the clustered columns\n")
