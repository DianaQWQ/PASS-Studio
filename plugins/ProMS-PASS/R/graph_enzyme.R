# Enzyme figures use a curated annotation table or explicit point-information file.

read_enzyme_coverage <- function(path) {
  tab <- utils::read.csv(path, check.names = FALSE, stringsAsFactors = FALSE,
                         fileEncoding = "UTF-8-BOM")
  if (!identical(names(tab), c("class", "family", "detected")) ||
      !nrow(tab) || anyNA(tab) ||
      any(!tab$class %in% c("Writer", "Eraser")) ||
      any(!nzchar(trimws(tab$family))) || anyDuplicated(tab$family) ||
      !is.numeric(tab$detected) ||
      any(!is.finite(tab$detected) | tab$detected < 0 |
            tab$detected != floor(tab$detected))) {
    stop("Coverage CSV needs class,family,detected with unique families and nonnegative integer counts")
  }
  tab
}

read_enzyme_points <- function(path, kind) {
  tab <- as.data.frame(readxl::read_excel(path, sheet = 1,
                                         .name_repair = "minimal"),
                       check.names = FALSE)
  if (ncol(tab) != 16L) stop("Point-information workbook needs 16 columns")
  names(tab) <- c("figure", "level", "source_file", "source_sheet",
                  "fc_source", "p_source", "family", "gene_id", "gene_name",
                  "accession", "fc", "log2fc_source", "p_value",
                  "color_group", "point_color", "highlight")
  figure <- if (kind == "scatter_protein") "fig2_protein_scatter.png" else
    "fig3_acetyl_scatter.png"
  tab <- tab[!is.na(tab$figure) & tab$figure == figure, , drop = FALSE]
  if (!nrow(tab)) stop("No matching enzyme points for: ", figure)
  tab$fc <- suppressWarnings(as.numeric(tab$fc))
  tab$p_value <- suppressWarnings(as.numeric(tab$p_value))
  tab <- tab[is.finite(tab$fc) & tab$fc > 0 &
               is.finite(tab$p_value) & tab$p_value > 0 &
               tab$p_value <= 1, , drop = FALSE]
  if (!nrow(tab)) stop("No valid enzyme FC/P-value points")
  tab$log2_fc <- log2(tab$fc)
  colors <- toupper(trimws(as.character(tab$point_color)))
  if (anyNA(colors) || any(!grepl("^#[0-9A-F]{6}$", colors))) {
    stop("Invalid point color in enzyme annotation workbook")
  }
  tab$highlighted <- colors != "#BDBDBD"
  gene <- as.character(tab$gene_name)
  id <- as.character(tab$gene_id)
  gene[is.na(gene)] <- ""
  id[is.na(id)] <- ""
  tab$label <- ifelse(nzchar(gene) &
                        (nchar(gene) < nchar(id) | !nzchar(id)), gene, id)
  tab
}

enzyme_graph <- function(tab, kind, title, up_fc, down_fc, p_threshold,
                         font_size = 11) {
  if (!requireNamespace("ggplot2", quietly = TRUE) ||
      !requireNamespace("ggrepel", quietly = TRUE)) {
    stop("Install ggplot2 and ggrepel")
  }
  if (kind == "coverage") {
    tab$family <- factor(tab$family, levels = tab$family)
    tab$class <- factor(tab$class, levels = c("Writer", "Eraser"))
    graph <- ggplot2::ggplot(tab, ggplot2::aes(x = family, y = detected, fill = class)) +
      ggplot2::geom_col(width = 0.66) +
      ggplot2::geom_text(ggplot2::aes(label = detected), vjust = -0.35,
                         family = "Arial", size = font_size / ggplot2::.pt) +
      ggplot2::scale_fill_manual(values = c(Writer = "#90BFF9", Eraser = "#F94040"),
                                 guide = "none") +
      ggplot2::facet_grid(~class, scales = "free_x", space = "free_x", switch = "x") +
      ggplot2::scale_y_continuous(expand = ggplot2::expansion(mult = c(0, 0.14))) +
      ggplot2::labs(title = if (!is.na(title) && nzchar(title)) title else NULL,
                    x = NULL, y = "Count") +
      prism_bar_theme(font_size) +
      ggplot2::theme(strip.background = ggplot2::element_blank(),
                     strip.placement = "outside",
                     strip.text = ggplot2::element_text(face = "bold"))
    return(graph)
  }
  colors <- if (kind == "scatter_protein")
    c(Highlighted = "#70AD47", Other = "#BDBDBD") else
    c(Highlighted = "#00B050", Other = "#BDBDBD")
  tab$group <- ifelse(tab$highlighted, "Highlighted", "Other")
  highlighted <- tab[tab$highlighted & nzchar(tab$label), , drop = FALSE]
  graph <- ggplot2::ggplot(tab,
                           ggplot2::aes(x = log2_fc, y = p_value)) +
    ggplot2::geom_point(ggplot2::aes(color = group), size = 2.6,
                        alpha = 0.8) +
    ggplot2::geom_vline(xintercept = log2(c(down_fc, 1, up_fc)),
                        linetype = "dotted", color = "#F39C12") +
    ggplot2::geom_hline(yintercept = p_threshold,
                        linetype = "dotted", color = "#F39C12") +
    ggplot2::scale_y_log10() +
    ggplot2::scale_color_manual(values = colors) +
    ggplot2::labs(title = title, x = "log2(Fold change)",
                  y = "P-value (log scale)", color = NULL) +
    ggplot2::theme_classic(base_size = font_size) +
    ggplot2::theme(plot.title = ggplot2::element_text(hjust = 0.5,
                                                       face = "bold"))
  if (nrow(highlighted)) {
    graph <- graph + ggrepel::geom_text_repel(
      data = highlighted, ggplot2::aes(label = label),
      size = 3 * font_size / 11, max.overlaps = Inf, seed = 42)
  }
  graph
}
