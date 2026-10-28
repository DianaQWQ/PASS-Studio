# Plot the filtered, protein-corrected acetylation result without recalculating it.

read_acetyl_plot_source <- function(run_dir) {
  run_dir <- normalizePath(run_dir, winslash = "/", mustWork = TRUE)
  if (!dir.exists(run_dir)) stop("Acetyl result is not a directory")
  manifest_path <- file.path(run_dir, "run_info.tsv")
  if (!file.exists(manifest_path)) stop("Acetyl result has no run_info.tsv")
  manifest <- utils::read.delim(
    manifest_path, check.names = FALSE, stringsAsFactors = FALSE,
    fileEncoding = "UTF-8-BOM", na.strings = character()
  )
  if (!identical(names(manifest), c("key", "value")) ||
      anyDuplicated(manifest$key) || any(!nzchar(manifest$key))) {
    stop("Invalid acetyl manifest")
  }
  values <- module_resolve_values(stats::setNames(manifest$value, manifest$key))
  needed <- c("status", "module", "stage", "workbook_md5", "csv_md5",
              "kept_rows", "up_rows", "down_rows")
  if (length(setdiff(needed, names(values))) ||
      !identical(values[["status"]], "complete") ||
      !identical(values[["module"]], "acetylation") ||
      !identical(values[["stage"]], "acetyl")) {
    stop("Selected directory is not a completed acetyl preprocess run")
  }
  files <- c(workbook = file.path(run_dir, "ace_pro_merged.xlsx"),
             csv = file.path(run_dir, "acetyl_results.csv"))
  if (any(!file.exists(files))) stop("Acetyl result is missing required files")
  tracked_files <- c(manifest_path, unname(files))
  tracked_hashes <- unname(tools::md5sum(tracked_files))
  expected <- c(values[["workbook_md5"]], values[["csv_md5"]])
  if (anyNA(tracked_hashes) ||
      any(!grepl("^[0-9a-fA-F]{32}$", expected)) ||
      !identical(tolower(tracked_hashes[-1L]), tolower(expected))) {
    stop("Acetyl result file hash mismatch")
  }
  count_keys <- c("kept_rows", "up_rows", "down_rows")
  counts <- stats::setNames(
    suppressWarnings(as.integer(values[count_keys])), count_keys)
  if (anyNA(counts) || any(counts < 0L) ||
      !identical(unname(as.character(counts)), unname(values[count_keys])) ||
      counts[["up_rows"]] + counts[["down_rows"]] > counts[["kept_rows"]]) {
    stop("Invalid acetyl row counts in manifest")
  }
  data <- utils::read.csv(files[["csv"]], check.names = FALSE,
                          stringsAsFactors = FALSE,
                          fileEncoding = "UTF-8-BOM", na.strings = c("", "NA", "N/A"))
  fields <- c("ACE protein accession", "Gene name",
              "FC (Corrected)", "P-value (Corrected)",
              "Correction protein accession")
  if (length(setdiff(fields, names(data))) ||
      nrow(data) != counts[["kept_rows"]]) {
    stop("Invalid acetyl_results.csv schema or row count")
  }
  gene <- as.character(data[["Gene name"]])
  accession <- as.character(data[["ACE protein accession"]])
  if (anyNA(gene) || any(!nzchar(trimws(gene))) || anyDuplicated(gene) ||
      anyNA(accession) || any(!nzchar(trimws(accession)))) {
    stop("Invalid gene or accession in acetyl_results.csv")
  }
  for (column in c("FC (Corrected)", "P-value (Corrected)")) {
    raw <- data[[column]]
    numeric <- suppressWarnings(as.numeric(raw))
    if (any(!is.na(raw) & is.na(numeric)) ||
        any(!is.na(numeric) & !is.finite(numeric))) {
      stop("Invalid numeric value in acetyl_results.csv: ", column)
    }
    data[[column]] <- numeric
  }
  pv <- data[["P-value (Corrected)"]]
  if (any(!is.na(pv) & (pv < 0 | pv > 1))) {
    stop("Invalid P-value in acetyl_results.csv")
  }
  if (!identical(unname(tools::md5sum(tracked_files)), tracked_hashes)) {
    stop("Acetyl result changed while reading it")
  }
  list(dir = run_dir, data = data, manifest = values,
       tracked_files = tracked_files, tracked_hashes = tracked_hashes)
}

make_acetyl_volcano <- function(source, preset) {
  if (!requireNamespace("ggplot2", quietly = TRUE)) stop("Install ggplot2")
  if (!requireNamespace("ggrepel", quietly = TRUE)) stop("Install ggrepel")
  input <- source$data
  fc <- input[["FC (Corrected)"]]
  pv <- input[["P-value (Corrected)"]]
  valid <- is.finite(fc) & fc > 0 & is.finite(pv) & pv >= 0 & pv <= 1
  if (!any(valid)) stop("No valid corrected FC and P-value rows for acetyl volcano")
  plotted <- input[valid, , drop = FALSE]
  fc <- fc[valid]
  pv <- pv[valid]
  positive <- pv[pv > 0]
  floor <- if (length(positive)) {
    max(min(positive) / 10, .Machine$double.xmin)
  } else {
    .Machine$double.xmin
  }
  displayed_p <- pv
  displayed_p[pv == 0] <- floor
  group <- rep("Unchanged", length(fc))
  group[fc >= 1.5 & pv < 0.05] <- "Up"
  group[fc <= 0.667 & pv < 0.05] <- "Down"
  plot_data <- data.frame(
    source_csv_row = which(valid) + 1L,
    ace_protein_accession = as.character(plotted[["ACE protein accession"]]),
    correction_protein_accession = as.character(
      plotted[["Correction protein accession"]]),
    gene = as.character(plotted[["Gene name"]]),
    fc = fc, p_value = pv, p_capped = pv == 0,
    log2_fc = log2(fc), neg_log10_p = -log10(displayed_p),
    group = factor(group, levels = c("Up", "Down", "Unchanged")),
    stringsAsFactors = FALSE
  )
  labels <- plot_data[0, , drop = FALSE]
  if (preset$label_top_each > 0L) {
    up <- plot_data[plot_data$group == "Up", , drop = FALSE]
    down <- plot_data[plot_data$group == "Down", , drop = FALSE]
    labels <- rbind(
      utils::head(up[order(-up$log2_fc), , drop = FALSE], preset$label_top_each),
      utils::head(down[order(down$log2_fc), , drop = FALSE], preset$label_top_each)
    )
  }
  colors <- c(Up = preset$up_color, Down = preset$down_color,
              Unchanged = preset$unchanged_color)
  plot <- ggplot2::ggplot(plot_data,
                          ggplot2::aes(x = log2_fc, y = neg_log10_p)) +
    ggplot2::geom_point(ggplot2::aes(color = group),
                        alpha = preset$point_alpha, size = preset$point_size) +
    ggplot2::geom_vline(xintercept = log2(c(0.667, 1.5)),
                        linetype = "dashed", linewidth = 0.5) +
    ggplot2::geom_hline(yintercept = -log10(0.05),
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

save_acetyl_volcano <- function(plot, preset, run_dir) {
  for (extension in c("pdf", "png", "svg")) {
    path <- file.path(run_dir, paste0("acetyl_volcano.", extension))
    if (file.exists(path)) stop("Refusing to overwrite plot: ", path)
    paper_save(filename = path, plot = plot,
                    width = preset$width_in, height = preset$height_in,
                    units = "in", dpi = preset$dpi)
  }
}
