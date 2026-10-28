read_plot_config <- function(path) {
  keys <- c("title", "width_in", "height_in", "dpi", "up_color",
            "down_color", "unchanged_color", "point_size", "point_alpha",
            "label_top_each", "font_family", "legend_position")
  values <- read_key_value_config(path, keys)
  for (key in c("up_color", "down_color", "unchanged_color")) {
    valid <- tryCatch({
      grDevices::col2rgb(values[[key]])
      TRUE
    }, error = function(e) FALSE)
    if (!valid) stop("Invalid plot color in ", key)
  }
  labels <- config_number(values, "label_top_each", lower = 0,
                          inclusive_lower = TRUE, upper = 100)
  dpi <- config_number(values, "dpi", lower = 0, upper = 2400)
  if (labels != as.integer(labels) || dpi != as.integer(dpi)) {
    stop("label_top_each and dpi must be integers")
  }
  legend <- values[["legend_position"]]
  if (!legend %in% c("right", "bottom", "left", "top", "none")) {
    stop("Invalid legend_position")
  }
  list(title = values[["title"]],
       width_in = config_number(values, "width_in", lower = 0, upper = 50),
       height_in = config_number(values, "height_in", lower = 0, upper = 50),
       dpi = as.integer(dpi),
       up_color = values[["up_color"]],
       down_color = values[["down_color"]],
       unchanged_color = values[["unchanged_color"]],
       point_size = config_number(values, "point_size", lower = 0, upper = 20),
       point_alpha = config_number(values, "point_alpha", lower = 0, upper = 1,
                                   inclusive_upper = TRUE),
       label_top_each = as.integer(labels),
       font_family = values[["font_family"]],
       font_size = config_font_size(values),
       legend_position = legend)
}

make_protein_volcano <- function(result, analysis, preset) {
  if (!requireNamespace("ggplot2", quietly = TRUE)) stop("Install ggplot2")
  if (!requireNamespace("ggrepel", quietly = TRUE)) stop("Install ggrepel")
  data <- result$all
  fc <- as.numeric(data[[result$fc_column]])
  pvalue <- as.numeric(data[["P-value"]])
  valid <- is.finite(fc) & fc > 0 & is.finite(pvalue) & pvalue >= 0
  input_excel_row <- which(result$keep)[valid] + 1L
  data <- data[valid, , drop = FALSE]
  fc <- fc[valid]
  pvalue <- pvalue[valid]
  if (!nrow(data)) stop("No valid FC and P-value rows available for volcano plot")

  positive_p <- pvalue[pvalue > 0]
  display_floor <- if (length(positive_p)) {
    max(min(positive_p) / 10, .Machine$double.xmin)
  } else {
    .Machine$double.xmin
  }
  p_capped <- pvalue == 0
  display_p <- pvalue
  display_p[p_capped] <- display_floor

  group <- rep("Unchanged", nrow(data))
  group[fc >= analysis$up_fc & pvalue < analysis$p_threshold] <- "Up"
  group[fc <= analysis$down_fc & pvalue < analysis$p_threshold] <- "Down"
  gene <- as.character(data[["Gene name"]])
  absent <- is.na(gene) | !nzchar(trimws(gene))
  gene[absent] <- as.character(data[["Protein accession"]][absent])
  plot_data <- data.frame(
    input_excel_row = input_excel_row,
    protein_accession = as.character(data[["Protein accession"]]),
    gene = gene, fc = fc, p_value = pvalue, p_capped = p_capped,
    log2_fc = log2(fc), neg_log10_p = -log10(display_p),
    group = factor(group, levels = c("Up", "Down", "Unchanged")),
    stringsAsFactors = FALSE
  )
  top_n <- preset$label_top_each
  labels <- plot_data[0, , drop = FALSE]
  if (top_n > 0L) {
    up <- plot_data[plot_data$group == "Up", , drop = FALSE]
    down <- plot_data[plot_data$group == "Down", , drop = FALSE]
    up <- up[order(-up$log2_fc), , drop = FALSE]
    down <- down[order(down$log2_fc), , drop = FALSE]
    labels <- rbind(utils::head(up, top_n), utils::head(down, top_n))
  }

  colors <- c(Up = preset$up_color, Down = preset$down_color,
              Unchanged = preset$unchanged_color)
  plot <- ggplot2::ggplot(plot_data,
                          ggplot2::aes(x = log2_fc, y = neg_log10_p)) +
    ggplot2::geom_point(ggplot2::aes(color = group),
                        alpha = preset$point_alpha, size = preset$point_size) +
    ggplot2::geom_vline(xintercept = log2(analysis$up_fc),
                        linetype = "dashed", linewidth = 0.5) +
    ggplot2::geom_vline(xintercept = log2(analysis$down_fc),
                        linetype = "dashed", linewidth = 0.5) +
    ggplot2::geom_hline(yintercept = -log10(analysis$p_threshold),
                        linetype = "dashed", linewidth = 0.5) +
    ggplot2::scale_color_manual(values = colors, drop = FALSE) +
    ggplot2::labs(title = preset$title, x = "log2(Fold Change)",
                  y = "-log10(P-value)", color = "Group") +
    ggplot2::theme_bw(base_family = preset$font_family,
                      base_size = preset$font_size) +
    ggplot2::theme(plot.title = ggplot2::element_text(
                     hjust = 0.5, size = 14 * preset$font_size / 11,
                     face = "bold"),
                   axis.title = ggplot2::element_text(
                     size = 12 * preset$font_size / 11),
                   legend.position = preset$legend_position)
  if (nrow(labels)) {
    plot <- plot + ggrepel::geom_text_repel(
      data = labels, ggplot2::aes(label = gene),
      size = 3 * preset$font_size / 11, color = "black", box.padding = 0.5,
      point.padding = 0.3, segment.color = "grey50",
      segment.size = 0.3, max.overlaps = 20, seed = 1)
  }
  list(plot = plot, data = plot_data)
}

save_protein_volcano <- function(plot, preset, run_dir) {
  for (extension in c("pdf", "png", "svg")) {
    path <- file.path(run_dir, paste0("protein_volcano.", extension))
    if (file.exists(path)) stop("Refusing to overwrite plot: ", path)
    paper_save(filename = path, plot = plot,
                    width = preset$width_in, height = preset$height_in,
                    units = "in", dpi = preset$dpi)
  }
}
