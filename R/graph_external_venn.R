# Read two independent identification tables and draw their accession overlap.

external_venn_read_set <- function(path, sheet, header_row, column) {
  if (!file.exists(path) || !grepl("\\.xlsx$", path, ignore.case = TRUE)) {
    stop("Identification input must be an existing .xlsx file: ", path)
  }
  if (!sheet %in% readxl::excel_sheets(path)) stop("Sheet not found: ", sheet)
  table <- as.data.frame(readxl::read_excel(
    path, sheet = sheet, skip = header_row - 1L,
    .name_repair = "minimal"), check.names = FALSE)
  if (!column %in% names(table)) stop("Column not found: ", column)
  raw <- table[[column]]
  values <- trimws(as.character(raw))
  values <- values[!is.na(raw) & nzchar(values) & values != "--"]
  unique(values)
}

external_venn_settings <- function(path) {
  values <- read_key_value_config(path, c("sheet_a", "sheet_b", "header_row_a",
                                           "header_row_b", "column_a", "column_b",
                                           "label_a", "label_b", "title", "dpi"))
  row_a <- as.integer(config_number(values, "header_row_a", lower = 1,
                                     upper = 100, inclusive_lower = TRUE))
  row_b <- as.integer(config_number(values, "header_row_b", lower = 1,
                                     upper = 100, inclusive_lower = TRUE))
  dpi <- as.integer(config_number(values, "dpi", lower = 72,
                                   upper = 1200, inclusive_lower = TRUE))
  if (any(!nzchar(values[c("sheet_a", "sheet_b", "column_a", "column_b",
                            "label_a", "label_b")]))) {
    stop("Venn sheet, column and label settings must be nonempty")
  }
  result <- as.list(values)
  result$header_row_a <- row_a
  result$header_row_b <- row_b
  result$dpi <- dpi
  result$font_size <- config_font_size(values)
  result$width_in <- if ("width_in" %in% names(values)) config_number(values,"width_in",lower=2,upper=30,inclusive_lower=TRUE) else 6
  result$height_in <- if ("height_in" %in% names(values)) config_number(values,"height_in",lower=2,upper=30,inclusive_lower=TRUE) else 4.5
  result
}

draw_external_venn <- function(path, counts, settings, type = "pdf") {
  if (type == "pdf") {
    grDevices::cairo_pdf(path, width=settings$width_in, height=settings$height_in, family=paper_family())
  } else if (type == "svg") {
    grDevices::svg(path, width=settings$width_in, height=settings$height_in, family=paper_family())
  } else {
    grDevices::png(path, width = settings$width_in, height = settings$height_in, units = "in",
                   res = settings$dpi, bg = "white")
  }
  on.exit(grDevices::dev.off())
  graphics::par(mar=c(2.5,0.5,3.2,0.5),family=paper_family())
  font_scale <- if (paper_active()) paper_number("label_size",8.1)/12 else settings$font_size / 11
  graphics::plot.new()
  graphics::plot.window(xlim = c(-1.5, 1.5), ylim = c(-1.5, 1.2), asp = 1)
  graphics::symbols(0.18, 0, circles = 0.95, inches = FALSE,
                    add = TRUE, fg = NA,
                    bg = grDevices::adjustcolor("#D65F5F", alpha.f = 0.55))
  graphics::symbols(-0.18, 0, circles = 0.95, inches = FALSE,
                    add = TRUE, fg = NA,
                    bg = grDevices::adjustcolor("#4878D1", alpha.f = 0.55))
  graphics::text(-1.00, 0, counts[["only_a"]], cex = if (paper_active()) paper_number("label_size",8.1)/12 else 1.2 * font_scale, font = 2)
  graphics::text(0, 0, counts[["both"]], cex = if (paper_active()) paper_number("label_size",8.1)/12 else 1.2 * font_scale, font = 2)
  graphics::text(1.00, 0, counts[["only_b"]], cex = if (paper_active()) paper_number("label_size",8.1)/12 else 1.2 * font_scale, font = 2)
  graphics::text(-0.9, -1.17,
                 sprintf("%s (n=%d)", settings$label_a, counts[["total_a"]]),
                 cex = if (paper_active()) paper_number("legend_size",8.1)/12 else 0.85 * font_scale)
  graphics::text(0.9, -1.17,
                 sprintf("%s (n=%d)", settings$label_b, counts[["total_b"]]),
                 cex = if (paper_active()) paper_number("legend_size",8.1)/12 else 0.85 * font_scale)
  graphics::title(main = settings$title, cex.main = if (paper_active()) paper_number("title_size",10.8)/12 else 1.05 * font_scale,
                  font.main = 2)
}
