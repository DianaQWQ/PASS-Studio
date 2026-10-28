# GO/KEGG bubble rendering for selected, normalized DAVID Chart rows.
# The original figure scripts are read-only style references. Selection and
# enrichment statistics are handled upstream; this module only draws the rows.

enrichment_plot_settings <- function(path) {
  tab <- utils::read.csv(path, check.names = FALSE, stringsAsFactors = FALSE,
                         fileEncoding = "UTF-8-BOM", na.strings = character())
  if (!identical(names(tab), c("key", "value")) || anyNA(tab$key) ||
      anyDuplicated(tab$key) || any(!nzchar(tab$key))) {
    stop("Enrichment settings must have unique key,value columns")
  }
  values <- stats::setNames(tab$value, tab$key)
  number <- function(key, default, lower, upper) {
    raw <- values[[key]]
    value <- if (is.null(raw) || !nzchar(raw)) default else
      suppressWarnings(as.numeric(raw))
    if (length(value) != 1L || !is.finite(value) || value < lower || value > upper) {
      stop("Invalid enrichment setting: ", key)
    }
    value
  }
  list(title = if (is.null(values[["title"]])) "" else values[["title"]],
       width_in = number("width_in", 10.4, 1, 50),
       height_in = number("height_in", 8, 1, 50),
       dpi = number("dpi", 300, 50, 1200),
       font_size = number("font_size", 12, 4, 72))
}

read_enrichment_plot_data <- function(path, kind) {
  if (length(kind) != 1L || !kind %in% c("go", "kegg")) {
    stop("Enrichment kind must be go or kegg")
  }
  tab <- utils::read.csv(path, check.names = FALSE, stringsAsFactors = FALSE,
                         fileEncoding = "UTF-8-BOM", na.strings = character())
  required <- c("category", "term_id", "term_name", "count", "benjamini",
                "fold_enrichment")
  if (length(setdiff(required, names(tab))) || !nrow(tab)) {
    stop("Enrichment plot input is empty or missing normalized columns")
  }
  categories <- if (kind == "go") c("BP", "CC", "MF") else "KEGG"
  if (anyNA(tab$category) || any(!tab$category %in% categories) ||
      anyNA(tab$term_name) || any(!nzchar(trimws(tab$term_name)))) {
    stop("Invalid enrichment category or term name")
  }
  for (name in c("count", "benjamini", "fold_enrichment")) {
    tab[[name]] <- suppressWarnings(as.numeric(tab[[name]]))
    if (any(!is.finite(tab[[name]])) || any(tab[[name]] < 0)) {
      stop("Invalid nonnegative enrichment value: ", name)
    }
  }
  if (any(tab$benjamini > 1)) stop("Benjamini must lie between 0 and 1")
  tab$category <- factor(tab$category, levels = categories)
  # Match the ascending Fold Enrichment ordering of the original R plots.
  tab <- tab[order(tab$category, tab$fold_enrichment, seq_len(nrow(tab))), , drop = FALSE]
  # Distinct row keys allow repeated labels in different GO categories and do
  # not merge separate records which happen to share the same term name.
  keys <- paste0("term_", seq_len(nrow(tab)))
  tab$plot_term <- factor(keys, levels = keys)
  # A reported zero is retained in the CSV. Clamp only the visual transform so
  # finite values can be mapped to the colour scale by ggplot2.
  tab$plot_log10_benjamini <- -log10(pmax(tab$benjamini, .Machine$double.xmin))
  rownames(tab) <- NULL
  tab
}

enrichment_bubble_plot <- function(data, kind, settings) {
  if (!requireNamespace("ggplot2", quietly = TRUE)) {
    stop("R package ggplot2 is required for GO/KEGG plotting")
  }
  font <- settings$font_size
  labels <- stats::setNames(as.character(data$term_name), as.character(data$plot_term))
  # Direct horizontal mapping preserves the coord_flip appearance of the old
  # scripts and gives each GO facet its own term axis with no empty rows.
  plot <- ggplot2::ggplot(data, ggplot2::aes(x = fold_enrichment, y = plot_term)) +
    ggplot2::geom_point(ggplot2::aes(size = count, colour = plot_log10_benjamini)) +
    ggplot2::scale_size(range = c(3, 7), name = "Count") +
    ggplot2::scale_colour_gradient(low = "blue", high = "red",
                                  name = "-log10(P_adjust)") +
    ggplot2::scale_y_discrete(labels = labels) +
    ggplot2::theme_bw(base_size = font, base_family = "sans") +
    ggplot2::labs(x = "Fold Enrichment", y = "", title = settings$title) +
    ggplot2::theme(
      axis.title = ggplot2::element_text(size = font + 2),
      axis.text = ggplot2::element_text(size = font, face = "bold"),
      plot.title = ggplot2::element_text(size = font + 5, hjust = 0.5, face = "bold"),
      legend.title = ggplot2::element_text(size = font + 2),
      legend.text = ggplot2::element_text(size = max(4, font - 2)),
      strip.text = ggplot2::element_text(size = font + 1, face = "bold")
    )
  if (kind == "go") {
    plot <- plot + ggplot2::facet_grid(category ~ ., scales = "free_y",
                                      space = "free_y", drop = TRUE)
  }
  plot
}

write_enrichment_bubble <- function(data_path, settings_path, kind, output_prefix) {
  if (!dir.exists(dirname(output_prefix))) {
    stop("The enrichment output directory must already exist")
  }
  targets <- paste0(output_prefix, c(".png", ".pdf", ".svg"))
  if (any(file.exists(targets))) stop("Refusing to overwrite an enrichment plot")
  settings <- enrichment_plot_settings(settings_path)
  data <- read_enrichment_plot_data(data_path, kind)
  plot <- paper_plot(enrichment_bubble_plot(data, kind, settings))
  if (!isTRUE(capabilities("cairo"))) {
    stop("This R runtime needs Cairo support to export GO/KEGG PNG, PDF and SVG")
  }
  draw <- function(path, type) {
    if (type == "png") {
      grDevices::png(filename = path, width = settings$width_in,
                     height = settings$height_in, units = "in", res = settings$dpi,
                     type = "cairo", bg = "white")
    } else if (type == "pdf") {
      grDevices::cairo_pdf(filename = path, width = settings$width_in,
                           height = settings$height_in, family = paper_family(), bg = "white")
    } else {
      grDevices::svg(filename = path, width = settings$width_in,
                     height = settings$height_in, family = paper_family(), bg = "white",
                     onefile = FALSE)
    }
    on.exit(grDevices::dev.off(), add = TRUE)
    print(plot)
  }
  for (i in seq_along(targets)) {
    draw(targets[[i]], c("png", "pdf", "svg")[[i]])
    if (!file.exists(targets[[i]]) || file.info(targets[[i]])$size <= 0) {
      stop("Enrichment export did not produce a nonempty file: ", targets[[i]])
    }
    cat("Saved ", toupper(c("png", "pdf", "svg")[[i]]), ": ", targets[[i]], "\n", sep = "")
  }
  invisible(targets)
}
