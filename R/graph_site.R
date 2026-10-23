# Protein-level site counts derived from the original site-level ACE workbook.
# This module deliberately does not use the corrected gene-level ACE result.

site_count_data <- function(path) {
  ace <- read_acetyl_input(path)
  source <- ace$data
  accession <- source[["Protein accession"]]
  ids <- unique(accession)
  first <- match(ids, accession)
  group <- match(accession, ids)
  counts <- matrix(0L, nrow = length(ids), ncol = 6L)
  for (j in seq_len(6L)) {
    counts[, j] <- tabulate(group[ace$intensity[, j] > 0], nbins = length(ids))
  }
  colnames(counts) <- paste0(c("SCRaV_1", "SCRaV_2", "SCRaV_3",
                                "Con_1", "Con_2", "Con_3"), "_count")
  total <- tabulate(group, nbins = length(ids))
  case_mean <- rowMeans(counts[, 1:3, drop = FALSE])
  control_mean <- rowMeans(counts[, 4:6, drop = FALSE])
  fc <- ifelse(control_mean > 0, case_mean / control_mean, NA_real_)
  pvalue <- vapply(seq_along(ids), function(i) {
    case <- counts[i, 1:3]
    control <- counts[i, 4:6]
    if (sum(case > 0) < 2L || sum(control > 0) < 2L) return(NA_real_)
    # With zero variance in both groups, the equal-variance test has a
    # deterministic limiting result: 0 for different means, undefined for
    # equal means. scipy.stats.ttest_ind uses the same convention here.
    if (all(case == case[[1L]]) && all(control == control[[1L]])) {
      return(if (case[[1L]] == control[[1L]]) NA_real_ else 0)
    }
    tryCatch(suppressWarnings(stats::t.test(case, control,
                                           var.equal = TRUE)$p.value),
             error = function(e) NA_real_)
  }, numeric(1))
  result <- data.frame(
    protein_accession = ids,
    gene = source[["Gene name"]][first],
    protein_description = source[["Protein description"]][first],
    total_sites = total,
    counts, check.names = FALSE,
    case_mean = case_mean, control_mean = control_mean,
    fc = fc, p_value = pvalue, stringsAsFactors = FALSE
  )
  result <- result[order(-result$total_sites, result$protein_accession), , drop = FALSE]
  rownames(result) <- NULL
  list(data = result, input_rows = nrow(source))
}

read_site_count_source <- function(path) {
  directory <- normalizePath(path, winslash = "/", mustWork = TRUE)
  manifest_path <- file.path(directory, "run_info.tsv")
  csv_path <- file.path(directory, "site_counts.csv")
  if (!file.exists(manifest_path) || !file.exists(csv_path)) {
    stop("Site count result is missing files")
  }
  tab <- utils::read.delim(manifest_path, check.names = FALSE,
                           stringsAsFactors = FALSE, fileEncoding = "UTF-8-BOM",
                           na.strings = character())
  if (!identical(names(tab), c("key", "value")) ||
      anyDuplicated(tab$key) || any(!nzchar(tab$key))) {
    stop("Invalid site count manifest")
  }
  values <- module_resolve_values(stats::setNames(tab$value, tab$key))
  if (!identical(values[["status"]], "complete") ||
      !identical(values[["stage"]], "site_count") ||
      !identical(values[["module"]], "graph_site")) {
    stop("Selected directory is not a complete site count result")
  }
  expected <- values[["site_counts_md5"]]
  actual <- unname(tools::md5sum(csv_path))
  if (is.null(expected) || !grepl("^[0-9a-fA-F]{32}$", expected) ||
      !identical(tolower(actual), tolower(expected))) {
    stop("Site count result hash mismatch")
  }
  data <- utils::read.csv(csv_path, check.names = FALSE,
                          stringsAsFactors = FALSE, fileEncoding = "UTF-8-BOM",
                          na.strings = c("", "NA", "N/A"))
  required <- c("protein_accession", "gene", "total_sites",
                "SCRaV_1_count", "SCRaV_2_count", "SCRaV_3_count",
                "Con_1_count", "Con_2_count", "Con_3_count",
                "fc", "p_value")
  if (length(setdiff(required, names(data))) || !nrow(data) ||
      anyDuplicated(data$protein_accession) ||
      anyNA(data$protein_accession) ||
      any(!nzchar(trimws(data$protein_accession)))) {
    stop("Invalid site count CSV")
  }
  if (!identical(unname(tools::md5sum(csv_path)), actual)) {
    stop("Site count CSV changed during reading")
  }
  list(dir = directory, data = data, manifest = values,
       tracked_files = c(manifest_path, csv_path),
       tracked_hashes = unname(tools::md5sum(c(manifest_path, csv_path))))
}

site_plot_settings <- function(path) {
  x <- read_key_value_config(path, c("title", "fc_threshold", "p_threshold",
                                    "label_top_each", "width_in", "height_in", "dpi"))
  list(title = x[["title"]],
       fc_threshold = config_number(x, "fc_threshold", lower = 1),
       p_threshold = config_number(x, "p_threshold", lower = 0, upper = 1,
                                   inclusive_upper = FALSE),
       label_top_each = as.integer(config_number(x, "label_top_each",
                                                 lower = 0, upper = 50,
                                                 inclusive_lower = TRUE)),
       width_in = config_number(x, "width_in", lower = 2, upper = 30),
       height_in = config_number(x, "height_in", lower = 2, upper = 30),
       font_size = config_font_size(x),
       dpi = as.integer(config_number(x, "dpi", lower = 72, upper = 1200,
                                      inclusive_lower = TRUE)))
}

site_volcano_plot <- function(data, settings) {
  if (!requireNamespace("ggplot2", quietly = TRUE) ||
      !requireNamespace("ggrepel", quietly = TRUE)) {
    stop("Install ggplot2 and ggrepel")
  }
  valid <- is.finite(data$fc) & data$fc > 0 &
    is.finite(data$p_value) & data$p_value >= 0 & data$p_value <= 1
  points <- data[valid, , drop = FALSE]
  if (!nrow(points)) stop("No valid site-count FC and P-value rows")
  positive <- points$p_value[points$p_value > 0]
  floor <- if (length(positive)) max(min(positive) / 10,
                                     .Machine$double.xmin) else .Machine$double.xmin
  points$log2_fc <- log2(points$fc)
  points$display_p <- ifelse(points$p_value == 0, floor, points$p_value)
  points$neg_log10_p <- -log10(points$display_p)
  points$p_zero <- points$p_value == 0
  points$group <- "Unchanged"
  points$group[points$fc > settings$fc_threshold &
                 points$p_value < settings$p_threshold] <- "Up"
  points$group[points$fc < 1 / settings$fc_threshold &
                 points$p_value < settings$p_threshold] <- "Down"
  points$group <- factor(points$group,
                         levels = c("Up", "Down", "Unchanged"))
  natural <- points[!points$p_zero, , drop = FALSE]
  up <- natural[natural$group == "Up", , drop = FALSE]
  down <- natural[natural$group == "Down", , drop = FALSE]
  labels <- rbind(utils::head(up[order(-up$log2_fc), , drop = FALSE],
                              settings$label_top_each),
                  utils::head(down[order(down$log2_fc), , drop = FALSE],
                              settings$label_top_each))
  points$labeled <- points$protein_accession %in% labels$protein_accession
  chart <- ggplot2::ggplot(points,
                           ggplot2::aes(x = log2_fc, y = neg_log10_p)) +
    ggplot2::geom_point(ggplot2::aes(color = group, shape = p_zero),
                        alpha = 0.75, size = 1.8) +
    ggplot2::geom_vline(xintercept = log2(c(1 / settings$fc_threshold,
                                           settings$fc_threshold)),
                        linetype = "dashed", color = "grey55") +
    ggplot2::geom_hline(yintercept = -log10(settings$p_threshold),
                        linetype = "dashed", color = "grey55") +
    ggplot2::scale_color_manual(values = c(Up = "#E41A1C", Down = "#377EB8",
                                          Unchanged = "#B1B6BF"), drop = FALSE) +
    ggplot2::scale_shape_manual(values = c(`FALSE` = 16, `TRUE` = 17),
                                 labels = c(`FALSE` = "P > 0", `TRUE` = "P = 0")) +
    ggplot2::labs(title = settings$title, x = "log2(Site-count fold change)",
                  y = "-log10(P-value)", color = "Group", shape = "P status") +
    ggplot2::theme_bw(base_size = 12 * settings$font_size / 11) +
    ggplot2::theme(plot.title = ggplot2::element_text(hjust = 0.5,
                                                       face = "bold"))
  if (nrow(labels)) {
    chart <- chart + ggrepel::geom_text_repel(
      data = labels, ggplot2::aes(label = gene),
      size = 3 * settings$font_size / 11,
      max.overlaps = 30, seed = 42)
  }
  list(plot = chart, data = points)
}
